#!/usr/bin/env python3
"""
HAR 网络抓包体检（har-network-audit）
------------------------------------
输入 Charles / Proxyman / Chrome DevTools / Safari 导出的 HAR 1.2 文件，输出：
  - 错误请求（4xx/5xx/无响应）
  - 慢请求（总耗时 / TTFB）
  - 重复请求（相同方法+URL 多次调用，识别短时间突发）
  - 大响应体、未启用压缩的大响应
  - 静态资源缓存头缺失
  - 明文 HTTP 请求
  - 隐私与安全观察：URL 查询参数、请求/响应头、请求体字段、响应体中的疑似个人信息
  - 域名分布与优先级建议

隐私设计（重要）：
  - 报告与 JSON 中 **绝不输出** 任何请求头/响应头的值、请求体/响应体原文
  - 敏感查询参数、疑似个人信息所在路径段、疑似 Token 的值一律替换为 *** / <redacted>
  - 响应体只统计「疑似个人信息的数量」，不输出样本
  - 全程本机运行，不联网

用法：
  python3 audit_har.py --input sample-api.har
  python3 audit_har.py --input sample-api.har --out report.md --json-out report.json
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import parse_qsl, unquote_plus, urlsplit

VERSION = "1.0.0"
DEFAULT_MAX_FILE_MB = 256
DEFAULT_MAX_SCAN_KB = 64
DEFAULT_MAX_TOTAL_SCAN_MB = 16
URL_MAX_LEN = 300

# ---------- 敏感判定规则（只判断 key / 形态，不保存敏感值） ----------

SENSITIVE_TOKENS = {
    "token", "secret", "password", "passwd", "pwd", "auth", "authorization",
    "session", "sessionid", "ticket", "signature", "sign", "sig",
    "phone", "mobile", "tel", "telephone", "idcard", "vin", "imei", "imsi",
    "idfa", "oaid", "lat", "lng", "lon", "longitude", "latitude", "location",
    "address", "cookie", "openid", "unionid", "plate", "platenumber", "licenseplate",
}
SENSITIVE_COMPOUNDS = {
    "apikey", "accesskey", "secretkey", "deviceid", "clientsecret",
    "accesstoken", "refreshtoken", "idtoken", "authtoken", "bankcard", "cardno",
}
SENSITIVE_HEADER_NAMES = {
    "authorization", "proxy-authorization", "cookie", "set-cookie",
    "x-token", "x-auth-token", "x-access-token", "x-api-key", "x-session-id",
    "x-id-token", "x-refresh-token",
}

# 负向后顾：只允许从连续字符合法的「串首」开始匹配，避免无 @ 的长串（base64/hex/URL-safe）
# 在每个起始位置反复回溯导致 O(L²) 退化；匹配结果与不加后顾完全一致。
PII_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PII_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
PII_IDCARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{3,}")
VIN_RE = re.compile(r"[A-HJ-NPR-Z0-9]{17}")
VIN_SCAN_RE = re.compile(r"(?<![A-HJ-NPR-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-HJ-NPR-Z0-9])")
TOKENISH_RE = re.compile(r"[A-Za-z0-9_-]{24,}")
LONG_HEX_RE = re.compile(r"[0-9a-fA-F]{24,}")

# 响应体扫描用的 PII 规则：(展示名, 正则, 是否要求包含数字)
RESPONSE_PII_PATTERNS = [
    ("手机号", PII_PHONE_RE, False),
    ("邮箱", PII_EMAIL_RE, False),
    ("身份证号", PII_IDCARD_RE, False),
    ("JWT", JWT_RE, False),
    ("疑似 VIN", VIN_SCAN_RE, True),
]

STATIC_TYPES = {"stylesheet", "script", "image", "font", "media"}
STATIC_EXTS = {
    ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".mp3", ".m4a", ".map",
}
FREE_TEXT_SECRET_RE = [
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), lambda m: m.group(1) + " ***"),
    (re.compile(r"(?i)(https?://[^/\s:@]+:)([^@\s/]+)(@)"), lambda m: m.group(1) + "***" + m.group(3)),
    (
        re.compile(
            r"(?i)\b([A-Za-z0-9_]*(?:token|api[_-]?key|secret|password|passwd|pwd|auth|session|"
            r"ticket|signature|phone|mobile|vin|idcard|plate|lat|lng|openid))([\"']?\s*[=:]\s*[\"']?)([^\s&\"'<>]+)"
        ),
        lambda m: m.group(1) + m.group(2) + "***",
    ),
    (JWT_RE, lambda m: "eyJ***"),
    (PII_EMAIL_RE, lambda m: "***@***"),
    (PII_PHONE_RE, lambda m: "***"),
]


class HarError(Exception):
    pass


def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (int(n), unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%.1f GB" % n


def pct(part, total):
    if not total:
        return "0.0%"
    return "%.1f%%" % (part * 100.0 / total)


def scrub_free_text(text):
    """清理自由文本（如错误信息）里的潜在敏感值，并截断。先处理证件号再处理 VIN，避免子串误伤。"""
    if not isinstance(text, str):
        return ""
    s = " ".join(text.split())
    s = PII_IDCARD_RE.sub("***", s)
    for pattern, repl in FREE_TEXT_SECRET_RE:
        s = pattern.sub(repl, s)

    def _mask_vin(m):
        v = m.group(0)
        return "***" if any(ch.isdigit() for ch in v) else v

    s = VIN_SCAN_RE.sub(_mask_vin, s)
    return s[:200]


@functools.lru_cache(maxsize=8192)
def is_sensitive_key(key):
    if not isinstance(key, str) or not key:
        return False
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    tokens = [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]
    if not tokens:
        return False
    if "".join(tokens) in SENSITIVE_COMPOUNDS:
        return True
    return any(t in SENSITIVE_TOKENS for t in tokens)


def looks_sensitive_value(value):
    """判断一个（已 URL 解码的）值是否像 PII 或 Token。"""
    if not isinstance(value, str) or len(value) < 6:
        return False
    if PII_EMAIL_RE.search(value) or PII_PHONE_RE.search(value) or PII_IDCARD_RE.search(value):
        return True
    if JWT_RE.search(value):
        return True
    if VIN_RE.fullmatch(value) and any(ch.isdigit() for ch in value):
        return True
    if TOKENISH_RE.fullmatch(value) and re.search(r"[A-Za-z]", value) and re.search(r"\d", value):
        return True
    if LONG_HEX_RE.fullmatch(value):
        return True
    return False


def should_mask_path_segment(segment):
    dec = unquote_plus(segment)
    if len(dec) < 6:
        return False
    # 使用 search 而非 fullmatch：覆盖 u13800138000、13800138000.json 这类嵌入形式
    if PII_EMAIL_RE.search(dec) or PII_PHONE_RE.search(dec) or PII_IDCARD_RE.search(dec):
        return True
    if JWT_RE.search(dec):
        return True
    for m in VIN_SCAN_RE.finditer(dec):
        if any(ch.isdigit() for ch in m.group(0)):
            return True
    for m in TOKENISH_RE.finditer(dec):
        tok = m.group(0)
        if re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok):
            return True
    if LONG_HEX_RE.search(dec):
        return True
    return False


def parse_request_url(raw_url):
    """解析并脱敏 URL。返回的字段都可以安全写入报告。"""
    if not isinstance(raw_url, str):
        raw_url = "" if raw_url is None else str(raw_url)
    try:
        parts = urlsplit(raw_url)
    except ValueError:
        return {
            "scheme": "", "host": "", "path": "/", "safe_url": "(无法解析的 URL)",
            "safe_base": "(无法解析的 URL)", "sensitive_params": [], "path_redacted": False,
        }
    scheme = (parts.scheme or "").lower()
    try:
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc += ":%d" % port
    if parts.username is not None or parts.password is not None:
        netloc = "***@" + netloc

    raw_path = parts.path or "/"
    segs = raw_path.split("/")
    masked_segs = []
    path_redacted = False
    for seg in segs:
        if seg and should_mask_path_segment(seg):
            masked_segs.append("<redacted>")
            path_redacted = True
        else:
            masked_segs.append(seg)
    path = "/".join(masked_segs)

    sensitive_params = []
    safe_pairs = []
    if parts.query:
        for pair in parts.query.split("&"):
            if not pair:
                continue
            if "=" in pair:
                k, v = pair.split("=", 1)
            else:
                k, v = pair, None
            try:
                k_dec = unquote_plus(k)
            except Exception:
                k_dec = k
            if is_sensitive_key(k_dec):
                sensitive_params.append(k_dec[:60] or "(空参数名)")
                safe_pairs.append(k + "=***")
            elif v is not None and looks_sensitive_value(unquote_plus(v)):
                safe_pairs.append(k + "=***")
            else:
                shown = k + ("=" + v if v is not None else "")
                if len(shown) > 120:
                    shown = shown[:117] + "..."
                safe_pairs.append(shown)
    query_display = "&".join(safe_pairs)
    safe_base = "%s://%s%s" % (scheme or "?", netloc or "?", path)
    safe_url = safe_base + (("?" + query_display) if query_display else "")
    if len(safe_url) > URL_MAX_LEN:
        safe_url = safe_url[: URL_MAX_LEN - 3] + "..."
    return {
        "scheme": scheme,
        "host": host,
        "path": path,
        "safe_url": safe_url,
        "safe_base": safe_base,
        "sensitive_params": sensitive_params,
        "path_redacted": path_redacted,
    }


def _num(v, default=0.0):
    try:
        f = float(v)
        if not math.isfinite(f):
            return default
        return f
    except (TypeError, ValueError, OverflowError):
        return default


def _num_or_none(v):
    try:
        f = float(v)
        if not math.isfinite(f) or f < 0:
            return None
        return f
    except (TypeError, ValueError, OverflowError):
        return None


def parse_ts(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        s = value.strip()
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def headers_to_dict(headers):
    """只取需要的响应头信息，不保留无关值。"""
    if not isinstance(headers, list):
        return {}
    out = {}
    for h in headers:
        if not isinstance(h, dict):
            continue
        name = h.get("name")
        if not isinstance(name, str):
            continue
        key = name.lower()
        val = h.get("value")
        if not isinstance(val, str):
            val = str(val if val is not None else "")
        if key in ("cache-control", "content-encoding", "etag", "expires", "last-modified", "content-type"):
            out[key] = (out.get(key, "") + ", " + val).strip(", ")[:200] if key in out else val[:200]
    return out


def sensitive_headers_in(headers):
    """返回 headers 中敏感头的名称集合（小写）；值一律忽略。"""
    found = set()
    if not isinstance(headers, list):
        return found
    for h in headers:
        if isinstance(h, dict) and isinstance(h.get("name"), str):
            low = h["name"].strip().lower()
            if low in SENSITIVE_HEADER_NAMES or is_sensitive_key(low.replace("-", "_")):
                found.add(low)
    return found


def classify_kind(rtype, mime, path):
    if rtype in STATIC_TYPES:
        return "static"
    ext = os.path.splitext(path.lower())[1]
    if ext in STATIC_EXTS:
        return "static"
    if rtype in ("xhr", "fetch") or "json" in mime or "xml" in mime:
        return "api"
    if path.startswith("/api") or re.search(r"/v\d+(?:\.\d+)?(?:/|$)", path):
        return "api"
    if "html" in mime or rtype == "document":
        return "doc"
    return "other"


def collect_sensitive_body_fields(entry):
    """只收集请求体中敏感字段的「字段名路径」，不保留、不输出任何值。"""
    req = entry.get("request")
    if not isinstance(req, dict):
        return set()
    post = req.get("postData")
    if not isinstance(post, dict):
        return set()
    text = post.get("text")
    if not isinstance(text, str) or not text:
        return set()
    mime = str(post.get("mimeType") or "").lower()
    if len(text) > 128 * 1024:
        text = text[: 128 * 1024]
    fields = set()
    stripped = text.lstrip()
    if "json" in mime or stripped.startswith("{") or stripped.startswith("["):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            return fields

        def walk(obj_, prefix, depth):
            if depth > 3:
                return
            if isinstance(obj_, dict):
                for k, v in obj_.items():
                    if not isinstance(k, str):
                        continue
                    p = (prefix + "." + k) if prefix else k
                    if is_sensitive_key(k):
                        fields.add(p[:80])
                    walk(v, p, depth + 1)
            elif isinstance(obj_, list):
                for it in obj_[:3]:
                    walk(it, prefix + "[]", depth + 1)

        try:
            walk(obj, "", 0)
        except RecursionError:
            pass
    elif "x-www-form-urlencoded" in mime:
        try:
            for k, _ in parse_qsl(text, keep_blank_values=True):
                if is_sensitive_key(k):
                    fields.add(k[:80])
        except Exception:
            pass
    return fields


def scan_response_pii(text, max_kb):
    """在响应体文本中只统计疑似个人信息出现次数，不返回样本。返回 (counts, scanned_chars)。"""
    if not isinstance(text, str) or len(text) < 16:
        return {}, 0
    limit = max(1, max_kb) * 1024
    chunk = text[:limit]
    counts = {}
    for label, pattern, need_digit in RESPONSE_PII_PATTERNS:
        try:
            if need_digit:
                n = 0
                for m in pattern.finditer(chunk):
                    if any(ch.isdigit() for ch in m.group(0)):
                        n += 1
                        if n >= 999:
                            break
            else:
                n = len(pattern.findall(chunk))
        except Exception:
            n = 0
        if n > 0:
            counts[label] = min(n, 999)
    return counts, len(chunk)


def load_har(path, max_file_mb):
    if not os.path.isfile(path):
        raise HarError("找不到 HAR 文件：%s" % path)
    size = os.path.getsize(path)
    if size > max_file_mb * 1024 * 1024:
        raise HarError(
            "HAR 文件过大（%.1f MB，上限 %d MB）。建议在抓包工具里过滤域名/只保留 API 后重新导出，"
            "或调整 --max-file-mb。" % (size / 1024.0 / 1024.0, max_file_mb)
        )
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            data = json.load(fh)
    except (ValueError, OSError, RecursionError, MemoryError) as exc:
        raise HarError("无法解析 HAR 文件（不是合法 JSON 或嵌套过深）：%s" % exc)
    if not isinstance(data, dict):
        raise HarError("HAR 顶层结构不是对象；请确认是标准 HAR 1.2 导出文件。")
    log = data.get("log")
    if not isinstance(log, dict) or not isinstance(log.get("entries"), list):
        raise HarError("HAR 文件缺少 log.entries 数组；请确认是标准 HAR 1.2 导出文件。")
    return log


def analyze_har(path, top=10, slow_ms=1000, large_kb=512, dup_window_ms=5000,
                max_scan_kb=DEFAULT_MAX_SCAN_KB, max_file_mb=DEFAULT_MAX_FILE_MB,
                max_total_scan_mb=DEFAULT_MAX_TOTAL_SCAN_MB):
    log = load_har(path, max_file_mb)
    entries = log["entries"]
    records = []
    skipped = 0
    scan_budget = int(max_total_scan_mb * 1024 * 1024)
    scan_budget_hit = False

    header_counts = Counter()
    query_params = Counter()   # (endpoint, param) -> count
    body_fields = Counter()    # (endpoint, field) -> count
    response_pii = Counter()   # (endpoint, label) -> count
    path_redacted_count = 0

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            skipped += 1
            continue
        req = entry.get("request") if isinstance(entry.get("request"), dict) else {}
        resp = entry.get("response") if isinstance(entry.get("response"), dict) else {}
        raw_url = req.get("url")
        if not isinstance(raw_url, str):
            raw_url = ""
        info = parse_request_url(raw_url)
        method = str(req.get("method") or "GET").upper()[:10]
        status = resp.get("status")
        try:
            status = int(status)
        except (TypeError, ValueError, OverflowError):
            status = 0
        if status < 0:
            status = 0
        time_ms = max(0.0, _num(entry.get("time")))
        timings = entry.get("timings") if isinstance(entry.get("timings"), dict) else {}
        wait_ms = _num_or_none(timings.get("wait"))
        content = resp.get("content") if isinstance(resp.get("content"), dict) else {}
        size = _num(content.get("size"))
        if size <= 0:
            size = _num(resp.get("bodySize"))
        size = int(max(0, size))
        mime = str(content.get("mimeType") or "").split(";")[0].strip().lower()
        rtype = str(entry.get("_resourceType") or req.get("_resourceType") or "").lower()
        resp_h = headers_to_dict(resp.get("headers"))
        req_h_names = sensitive_headers_in(req.get("headers"))
        resp_h_names = sensitive_headers_in(resp.get("headers"))
        for hname in req_h_names:
            header_counts[("request", hname)] += 1
        for hname in resp_h_names:
            header_counts[("response", hname)] += 1

        encoding = resp_h.get("content-encoding", "").strip().lower()
        compressed = bool(encoding) and encoding != "identity"
        cache_control = resp_h.get("cache-control", "")
        has_validator = any(resp_h.get(k) for k in ("etag", "expires", "last-modified"))
        kind = classify_kind(rtype, mime, info["path"])

        started = parse_ts(entry.get("startedDateTime"))

        # 隐私收集（只收集字段名/计数）
        if info["sensitive_params"]:
            for p in set(info["sensitive_params"]):
                query_params[(info["safe_base"], p)] += 1
        if info["path_redacted"]:
            path_redacted_count += 1
        fields = collect_sensitive_body_fields(entry)
        for f in fields:
            body_fields[(info["safe_base"], f)] += 1

        # 响应体 PII 扫描（有全局扫描预算，避免超大 HAR 卡顿）
        if scan_budget > 0 and content.get("text") and content.get("encoding") != "base64":
            text = content.get("text")
            text_mime = (str(content.get("mimeType") or mime) or "").lower()
            text_like = any(t in text_mime for t in ("json", "text/", "xml", "javascript", "x-www-form-urlencoded"))
            if not text_like and isinstance(text, str) and text.lstrip()[:1] in ("{", "["):
                text_like = True
            if text_like and isinstance(text, str):
                counts, scanned = scan_response_pii(text, max_scan_kb)
                scan_budget -= scanned
                if scan_budget <= 0:
                    scan_budget_hit = True
                for label, cnt in counts.items():
                    response_pii[(info["safe_base"], label)] += cnt

        records.append(
            {
                "seq": idx,
                "method": method,
                "safe_url": info["safe_url"],
                "safe_base": info["safe_base"],
                "scheme": info["scheme"],
                "host": info["host"],
                "status": status,
                "time_ms": round(time_ms, 1),
                "wait_ms": round(wait_ms, 1) if wait_ms is not None else None,
                "size": size,
                "mime": mime[:80],
                "kind": kind,
                "compressed": compressed,
                "cache_control": cache_control[:120],
                "has_validator": has_validator,
                "started": started,
                "error": scrub_free_text(entry.get("_error") or resp.get("_error") or ""),
                "_raw_url": raw_url,
            }
        )

    n = len(records)
    total_size = sum(r["size"] for r in records)
    status_classes = Counter()
    for r in records:
        st = r["status"]
        if st == 0:
            status_classes["无响应"] += 1
        elif 200 <= st < 300:
            status_classes["2xx"] += 1
        elif 300 <= st < 400:
            status_classes["3xx"] += 1
        elif 400 <= st < 500:
            status_classes["4xx"] += 1
        elif st >= 500:
            status_classes["5xx"] += 1
        else:
            status_classes["其他"] += 1

    starts = [r["started"] for r in records if r["started"] is not None]
    ends = [r["started"] + r["time_ms"] / 1000.0 for r in records if r["started"] is not None]
    duration_ms = round((max(ends) - min(starts)) * 1000.0, 1) if starts else None

    domains = Counter()
    domain_size = Counter()
    for r in records:
        if r["host"]:
            domains[r["host"]] += 1
            domain_size[r["host"]] += r["size"]

    def public(r):
        return {k: v for k, v in r.items() if not k.startswith("_")}

    # 错误请求
    error_records = [r for r in records if r["status"] == 0 or r["status"] >= 400]
    error_records.sort(key=lambda r: (0 if (r["status"] >= 500 or r["status"] == 0) else 1, -r["size"], r["seq"]))
    errors_out = []
    for r in error_records[: max(top, 20)]:
        d = public(r)
        d.pop("started", None)
        errors_out.append(d)
    error_total = len(error_records)

    # 慢请求
    slow_records = [r for r in records if r["time_ms"] >= slow_ms]
    slowest = sorted(records, key=lambda r: (-r["time_ms"], r["seq"]))[:top]
    slowest_out = []
    for r in slowest:
        d = public(r)
        d["over_threshold"] = r["time_ms"] >= slow_ms
        d.pop("started", None)
        slowest_out.append(d)
    ttfb_candidates = [r for r in records if r["wait_ms"] is not None]
    slowest_ttfb = sorted(ttfb_candidates, key=lambda r: (-(r["wait_ms"] or 0), r["seq"]))[: min(5, top)]
    slowest_ttfb_out = []
    for r in slowest_ttfb:
        d = public(r)
        d.pop("started", None)
        slowest_ttfb_out.append(d)

    # 重复请求
    by_key = defaultdict(list)
    for r in records:
        by_key[(r["method"], r["_raw_url"])].append(r)
    dup_groups = []
    for (method, _raw), items in by_key.items():
        if len(items) < 2:
            continue
        ordered = sorted(items, key=lambda r: (r["started"] if r["started"] is not None else 0, r["seq"]))
        gaps = []
        if all(r["started"] is not None for r in ordered):
            for a, b in zip(ordered, ordered[1:]):
                gaps.append((b["started"] - a["started"]) * 1000.0)
        min_gap = min(gaps) if gaps else None
        dup_groups.append(
            {
                "method": method,
                "url": ordered[0]["safe_url"],
                "count": len(ordered),
                "min_gap_ms": round(min_gap, 1) if min_gap is not None else None,
                "burst": bool(min_gap is not None and min_gap <= dup_window_ms),
                "total_time_ms": round(sum(r["time_ms"] for r in ordered), 1),
                "total_size": sum(r["size"] for r in ordered),
            }
        )
    dup_groups.sort(key=lambda g: (-g["count"], -g["total_size"]))
    dup_total_groups = len(dup_groups)
    dup_burst_groups = sum(1 for g in dup_groups if g["burst"])

    # 大响应 / 未压缩
    large_threshold = int(large_kb * 1024)
    large_records = [r for r in records if r["size"] >= large_threshold]
    large_records.sort(key=lambda r: (-r["size"], r["seq"]))
    large_out = []
    for r in large_records[:top]:
        d = public(r)
        d.pop("started", None)
        large_out.append(d)
    uncompressed_large = [
        r for r in records
        if r["size"] >= 50 * 1024 and not r["compressed"] and r["kind"] in ("api", "doc", "other")
        and (r["mime"].startswith("text/") or "json" in r["mime"] or "xml" in r["mime"] or "html" in r["mime"] or r["mime"] == "")
    ]
    uncompressed_large.sort(key=lambda r: -r["size"])

    # 静态资源缓存
    missing_cache = []
    no_cache_assets = []
    for r in records:
        if r["kind"] != "static" or r["method"] != "GET" or r["status"] != 200:
            continue
        cc = (r["cache_control"] or "").lower()
        if not cc and not r["has_validator"]:
            missing_cache.append(r)
        elif "no-store" in cc or "no-cache" in cc:
            no_cache_assets.append(r)
    missing_cache.sort(key=lambda r: -r["size"])
    no_cache_assets.sort(key=lambda r: -r["size"])

    def brief(recs):
        out = []
        for r in recs:
            d = public(r)
            d.pop("started", None)
            out.append(d)
        return out

    # 明文 HTTP
    http_records = [r for r in records if r["scheme"] == "http"]
    local_hosts = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
    http_nonlocal = [r for r in http_records if r["host"] not in local_hosts]
    http_hosts = sorted(set(r["host"] for r in http_records if r["host"]))
    plaintext = {
        "count": len(http_records),
        "nonlocal_count": len(http_nonlocal),
        "hosts": http_hosts[:10],
        "examples": brief(http_records[: min(5, top)]),
    }

    # 隐私汇总（总数按完整 Counter 计算，展示列表才截断）
    total_query_count = sum(query_params.values())
    total_body_count = sum(body_fields.values())
    total_pii_hits = sum(response_pii.values())
    query_list = [
        {"endpoint": ep, "param": param, "count": cnt}
        for (ep, param), cnt in query_params.most_common(top * 2)
    ]
    body_list = [
        {"endpoint": ep, "field": field, "count": cnt}
        for (ep, field), cnt in body_fields.most_common(top * 2)
    ]
    pii_list = [
        {"endpoint": ep, "type": label, "count": cnt}
        for (ep, label), cnt in response_pii.most_common(top * 2)
    ]
    header_list = [
        {"scope": scope, "header": header, "count": cnt}
        for (scope, header), cnt in header_counts.most_common()
    ]
    privacy = {
        "query_params": query_list,
        "headers": header_list,
        "body_fields": body_list,
        "response_pii": pii_list,
        "path_redacted_count": path_redacted_count,
        "scan_budget_hit": scan_budget_hit,
    }

    # 建议优先级
    priorities = []
    if http_nonlocal:
        priorities.append({
            "level": "P0", "title": "存在明文 HTTP 请求",
            "detail": "%d 个请求走 http://（涉及域名：%s）。抓包可以被中间人读取/篡改，请确认是否全部切换 HTTPS 或 ATS 已拦截。"
            % (len(http_nonlocal), "、".join(sorted(set(r["host"] for r in http_nonlocal))[:5])),
        })
    if query_list:
        priorities.append({
            "level": "P0", "title": "敏感信息出现在 URL 查询参数",
            "detail": "%d 个请求携带敏感查询参数（%s）。URL 会进入访问日志、代理日志和崩溃报告，令牌/手机号/VIN 应放到请求体或 Header，并确认已经 HTTPS。"
            % (total_query_count, "、".join(sorted(set(q["param"] for q in query_list))[:6])),
        })
    if pii_list:
        priorities.append({
            "level": "P0", "title": "响应体中出现疑似个人信息",
            "detail": "共命中 %d 处（%s），报告仅计数不展示内容。确认接口是否返回了超出业务需要的字段，能否脱敏/裁剪。"
            % (total_pii_hits, "、".join(sorted(set(p["type"] for p in pii_list)))),
        })
    if body_list:
        priorities.append({
            "level": "P1", "title": "请求体包含敏感字段（仅统计字段名，值已忽略）",
            "detail": "字段：%s。登录等场景常见；分享 HAR 文件前务必脱敏或使用本报告代替。"
            % "、".join(sorted(set(b["field"] for b in body_list))[:8]),
        })
    if header_list:
        priorities.append({
            "level": "P2", "title": "请求/响应头包含鉴权或会话字段（值已忽略）",
            "detail": "字段：%s。HTTPS 下属于正常用法；请确认 HAR 原文件不随意外传，CI 日志里不要打印这些头。"
            % "、".join(sorted(set(h["header"] for h in header_list))[:8]),
        })
    err5 = sum(1 for r in error_records if r["status"] >= 500 or r["status"] == 0)
    err4 = error_total - err5
    if err5:
        priorities.append({
            "level": "P1", "title": "存在服务端错误 / 无响应请求",
            "detail": "%d 个请求返回 5xx 或无响应，优先排查。" % err5,
        })
    if err4:
        priorities.append({
            "level": "P2", "title": "存在 4xx 请求",
            "detail": "%d 个请求返回 4xx，检查参数、鉴权或路径是否正确。" % err4,
        })
    if slow_records:
        worst = slowest[0] if slowest else None
        priorities.append({
            "level": "P1", "title": "存在慢请求",
            "detail": "%d 个请求耗时 ≥ %d ms，最慢 %s（%.0f ms）。"
            % (len(slow_records), slow_ms, worst["safe_url"] if worst else "-", worst["time_ms"] if worst else 0),
        })
    if dup_groups:
        priorities.append({
            "level": "P1", "title": "存在重复请求",
            "detail": "%d 组重复调用（其中 %d 组发生在 %d ms 内），可能重复拉取同一数据；结合业务判断是否合并、缓存或防抖。"
            % (dup_total_groups, dup_burst_groups, dup_window_ms),
        })
    if uncompressed_large:
        priorities.append({
            "level": "P1", "title": "大响应未启用压缩",
            "detail": "%d 个 ≥50KB 的文本/JSON 响应没有 Content-Encoding，建议服务端开启 gzip/br。"
            % len(uncompressed_large),
        })
    if large_records:
        priorities.append({
            "level": "P2", "title": "存在大响应体",
            "detail": "%d 个响应 ≥ %d KB，最大 %s（%s）。考虑分页、字段裁剪或按需加载。"
            % (len(large_records), large_kb, large_records[0]["safe_url"], human(large_records[0]["size"])),
        })
    if missing_cache or no_cache_assets:
        priorities.append({
            "level": "P2", "title": "静态资源缓存策略缺失或禁用",
            "detail": "无 Cache-Control/校验头的静态资源 %d 个；明确 no-store/no-cache 的 %d 个。"
            % (len(missing_cache), len(no_cache_assets)),
        })
    if not priorities:
        priorities.append({
            "level": "OK", "title": "未发现明显问题",
            "detail": "请求错误、慢请求、重复调用、缓存与隐私检查均未触发。",
        })
    level_order = {"P0": 0, "P1": 1, "P2": 2, "OK": 3}
    priorities.sort(key=lambda p: level_order.get(p["level"], 9))

    summary = {
        "requests": n,
        "skipped_entries": skipped,
        "status_classes": dict(status_classes),
        "total_response_bytes": total_size,
        "duration_ms": duration_ms,
        "domain_count": len(domains),
        "errors": error_total,
        "errors_5xx_or_empty": err5,
        "errors_4xx": err4,
        "slow_count": len(slow_records),
        "duplicate_groups": dup_total_groups,
        "duplicate_burst_groups": dup_burst_groups,
        "large_count": len(large_records),
        "uncompressed_large_count": len(uncompressed_large),
        "missing_cache_count": len(missing_cache),
        "no_cache_asset_count": len(no_cache_assets),
        "http_count": len(http_records),
        "http_nonlocal_count": len(http_nonlocal),
        "sensitive_query_count": total_query_count,
        "sensitive_body_field_count": total_body_count,
        "response_pii_hits": total_pii_hits,
        "scan_budget_hit": scan_budget_hit,
    }

    top_domains = [
        {"host": h, "count": c, "size": domain_size[h]}
        for h, c in domains.most_common(top)
    ]

    return {
        "version": VERSION,
        "input": path,
        "thresholds": {
            "slow_ms": slow_ms, "large_kb": large_kb, "dup_window_ms": dup_window_ms,
            "max_scan_kb": max_scan_kb, "max_total_scan_mb": max_total_scan_mb,
        },
        "summary": summary,
        "priorities": priorities,
        "errors": errors_out,
        "errors_total": error_total,
        "slowest": slowest_out,
        "slow_count": len(slow_records),
        "slowest_ttfb": slowest_ttfb_out,
        "duplicates": dup_groups[:top],
        "duplicates_total_groups": dup_total_groups,
        "large_responses": large_out,
        "large_total": len(large_records),
        "uncompressed_large": brief(uncompressed_large[:top]),
        "missing_cache": brief(missing_cache[:top]),
        "missing_cache_total": len(missing_cache),
        "no_cache_assets": brief(no_cache_assets[:top]),
        "no_cache_assets_total": len(no_cache_assets),
        "plaintext_http": plaintext,
        "privacy": privacy,
        "domains": top_domains,
    }


# ---------------- Markdown ----------------

def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def _ms(v):
    if v is None:
        return "-"
    if v >= 1000:
        return "%.2f s" % (v / 1000.0)
    return "%.0f ms" % v


def render_report(res, top=10):
    s = res["summary"]
    out = []
    out.append("# HAR 网络请求体检报告")
    out.append("")
    out.append("- 输入：`%s`" % _esc(res["input"]))
    out.append(
        "- 请求数：**%d** ｜ 响应体合计：**%s** ｜ 域名数：%d%s"
        % (
            s["requests"], human(s["total_response_bytes"]), s["domain_count"],
            (" ｜ 抓包时间跨度：%s" % _ms(s["duration_ms"])) if s["duration_ms"] is not None else "",
        )
    )
    status_line = "、".join("%s %d" % (k, v) for k, v in s["status_classes"].items()) or "无"
    out.append("- 状态分布：%s" % status_line)
    out.append(
        "- 阈值：慢请求 ≥ %d ms ｜ 大响应 ≥ %d KB ｜ 重复请求窗口 ≤ %d ms"
        % (res["thresholds"]["slow_ms"], res["thresholds"]["large_kb"], res["thresholds"]["dup_window_ms"])
    )
    out.append("")

    out.append("## 体检结论（按优先级）")
    out.append("")
    for p in res["priorities"]:
        prefix = "[%s]" % p["level"]
        out.append("- **%s %s**：%s" % (prefix, p["title"], p["detail"]))
    out.append("")
    out.append("> 隐私说明：本报告已对 URL 中敏感参数、疑似 Token/手机号/VIN 的路径段做脱敏；不包含请求头/响应头的值（仅缓存分析展示 Cache-Control 指令），也不包含请求体/响应体原文。")
    out.append("")

    # 1 错误
    out.append("## 1. 错误请求（共 %d）" % res["errors_total"])
    out.append("")
    if not res["errors"]:
        out.append("未发现 4xx / 5xx / 无响应请求。")
        out.append("")
    else:
        out.append("| 状态 | 方法 | 地址 | 耗时 | 响应体 | 说明 |")
        out.append("|------|------|------|------|--------|------|")
        for r in res["errors"]:
            st = str(r["status"]) if r["status"] else "无响应"
            note = r.get("error") or ("服务端错误" if r["status"] >= 500 else ("客户端错误" if r["status"] >= 400 else "无响应"))
            out.append("| %s | %s | `%s` | %s | %s | %s |" % (st, r["method"], _esc(r["safe_url"]), _ms(r["time_ms"]), human(r["size"]), _esc(note)))
        if res["errors_total"] > len(res["errors"]):
            out.append("")
            out.append("其余 %d 个错误请求已省略。" % (res["errors_total"] - len(res["errors"])))
        out.append("")

    # 2 慢请求
    out.append("## 2. 慢请求 Top %d（≥ %d ms 共 %d 个）" % (min(top, len(res["slowest"])), res["thresholds"]["slow_ms"], res["slow_count"]))
    out.append("")
    if not res["slowest"]:
        out.append("无请求数据。")
        out.append("")
    else:
        out.append("| 耗时 | TTFB | 方法 | 地址 | 状态 | 响应体 | 标记 |")
        out.append("|------|------|------|------|------|--------|------|")
        for r in res["slowest"]:
            mark = "⚠️ 慢" if r.get("over_threshold") else ""
            out.append("| %s | %s | %s | `%s` | %s | %s | %s |" % (_ms(r["time_ms"]), _ms(r["wait_ms"]), r["method"], _esc(r["safe_url"]), r["status"], human(r["size"]), mark))
        out.append("")
        if res["slowest_ttfb"]:
            out.append("TTFB（服务端首字节等待）最高：")
            out.append("")
            out.append("| TTFB | 总耗时 | 方法 | 地址 |")
            out.append("|------|--------|------|------|")
            for r in res["slowest_ttfb"]:
                out.append("| %s | %s | %s | `%s` |" % (_ms(r["wait_ms"]), _ms(r["time_ms"]), r["method"], _esc(r["safe_url"])))
            out.append("")

    # 3 重复请求
    out.append("## 3. 重复请求（共 %d 组）" % res["duplicates_total_groups"])
    out.append("")
    if not res["duplicates"]:
        out.append("未发现相同 方法+URL 的重复请求。")
        out.append("")
    else:
        out.append("| 次数 | 最小间隔 | 方法 | 地址 | 累计耗时 | 累计响应体 | 短时突发 |")
        out.append("|------|----------|------|------|----------|------------|----------|")
        for g in res["duplicates"]:
            gap = _ms(g["min_gap_ms"]) if g["min_gap_ms"] is not None else "-"
            out.append("| %d | %s | %s | `%s` | %s | %s | %s |" % (g["count"], gap, g["method"], _esc(g["url"]), _ms(g["total_time_ms"]), human(g["total_size"]), "是" if g["burst"] else "否"))
        out.append("")

    # 4 大响应
    out.append("## 4. 大响应与压缩（≥ %d KB 共 %d 个）" % (res["thresholds"]["large_kb"], res["large_total"]))
    out.append("")
    if not res["large_responses"]:
        out.append("未发现超过阈值的大响应。")
        out.append("")
    else:
        out.append("| 响应体 | 压缩 | 方法 | 地址 | 状态 | 类型 |")
        out.append("|--------|------|------|------|------|------|")
        for r in res["large_responses"]:
            out.append("| %s | %s | %s | `%s` | %s | %s |" % (human(r["size"]), "是" if r["compressed"] else "**否**", r["method"], _esc(r["safe_url"]), r["status"], _esc(r["mime"] or "-")))
        out.append("")
    if res["uncompressed_large"]:
        out.append("未启用压缩的大文本/JSON 响应：")
        out.append("")
        for r in res["uncompressed_large"]:
            out.append("- `%s`（%s，%s）" % (_esc(r["safe_url"]), human(r["size"]), _esc(r["mime"] or "未知类型")))
        out.append("")

    # 5 缓存
    out.append("## 5. 静态资源缓存（缺少缓存策略 %d 个，禁用缓存 %d 个）" % (res["missing_cache_total"], res["no_cache_assets_total"]))
    out.append("")
    if not res["missing_cache"] and not res["no_cache_assets"]:
        out.append("静态资源缓存头正常。")
        out.append("")
    else:
        if res["missing_cache"]:
            out.append("缺少 Cache-Control / ETag / Expires / Last-Modified：")
            out.append("")
            out.append("| 资源 | 大小 | 状态 |")
            out.append("|------|------|------|")
            for r in res["missing_cache"]:
                out.append("| `%s` | %s | %s |" % (_esc(r["safe_url"]), human(r["size"]), r["status"]))
            out.append("")
        if res["no_cache_assets"]:
            out.append("静态资源被标记为 no-store / no-cache：")
            out.append("")
            out.append("| 资源 | Cache-Control | 大小 |")
            out.append("|------|---------------|------|")
            for r in res["no_cache_assets"]:
                out.append("| `%s` | `%s` | %s |" % (_esc(r["safe_url"]), _esc(r["cache_control"]), human(r["size"])))
            out.append("")

    # 6 明文
    pt = res["plaintext_http"]
    out.append("## 6. 明文 HTTP 请求（共 %d 个，其中非本机 %d 个）" % (pt["count"], pt["nonlocal_count"]))
    out.append("")
    if pt["count"] == 0:
        out.append("未发现明文 HTTP 请求。")
        out.append("")
    else:
        out.append("- 涉及域名：%s" % ("、".join(pt["hosts"]) or "-"))
        for r in pt["examples"]:
            out.append("- `%s`（%s）" % (_esc(r["safe_url"]), r["method"]))
        out.append("")

    # 7 隐私
    out.append("## 7. 隐私与安全观察（所有值均已脱敏/忽略）")
    out.append("")
    pv = res["privacy"]
    out.append("### 7.1 敏感查询参数")
    out.append("")
    if not pv["query_params"]:
        out.append("未发现。")
    else:
        out.append("| 接口（不含查询串） | 参数名 | 请求数 |")
        out.append("|--------------------|--------|--------|")
        for q in pv["query_params"]:
            out.append("| `%s` | `%s` | %d |" % (_esc(q["endpoint"]), _esc(q["param"]), q["count"]))
    out.append("")
    out.append("### 7.2 敏感请求/响应头（只列名称与次数，不读取值）")
    out.append("")
    if not pv["headers"]:
        out.append("未发现。")
    else:
        out.append("| 位置 | 头名称 | 出现次数 |")
        out.append("|------|--------|----------|")
        for h in pv["headers"]:
            out.append("| %s | `%s` | %d |" % ("请求" if h["scope"] == "request" else "响应", _esc(h["header"]), h["count"]))
    out.append("")
    out.append("### 7.3 请求体敏感字段（只列字段名，不读取值）")
    out.append("")
    if not pv["body_fields"]:
        out.append("未发现。")
    else:
        out.append("| 接口 | 字段路径 | 出现次数 |")
        out.append("|------|----------|----------|")
        for b in pv["body_fields"]:
            out.append("| `%s` | `%s` | %d |" % (_esc(b["endpoint"]), _esc(b["field"]), b["count"]))
    out.append("")
    out.append("### 7.4 响应体疑似个人信息（只计数，不展示内容）")
    out.append("")
    if not pv["response_pii"]:
        out.append("未发现。")
    else:
        out.append("| 接口 | 类型 | 命中次数 |")
        out.append("|------|------|----------|")
        for p in pv["response_pii"]:
            out.append("| `%s` | %s | %d |" % (_esc(p["endpoint"]), _esc(p["type"]), p["count"]))
    if pv["path_redacted_count"]:
        out.append("")
        out.append("- 另有 %d 个请求的 URL 路径包含疑似敏感值，已在地址中替换为 `<redacted>`。" % pv["path_redacted_count"])
    if pv["scan_budget_hit"]:
        out.append("")
        out.append("- 注：响应体扫描达到总预算上限，后续响应体未做 PII 模式扫描（可用 `--max-total-scan-mb` 调整）。")
    out.append("")

    # 8 域名
    out.append("## 8. 域名分布 Top %d" % len(res["domains"]))
    out.append("")
    if res["domains"]:
        out.append("| 域名 | 请求数 | 响应体合计 |")
        out.append("|------|--------|------------|")
        for d in res["domains"]:
            out.append("| `%s` | %d | %s |" % (_esc(d["host"]), d["count"], human(d["size"])))
    else:
        out.append("无。")
    out.append("")

    # 建议
    out.append("## 建议清单")
    out.append("")
    tips = []
    if pt["nonlocal_count"]:
        tips.append("把所有非本机 HTTP 请求切到 HTTPS，检查 ATS 配置是否允许了明文。")
    if pv["query_params"]:
        tips.append("把 URL 里的 token/手机号/VIN 等挪到请求体或 Header，避免进入访问日志与代理日志。")
    if pv["response_pii"]:
        tips.append("与后端确认响应字段最小必要原则，对手机号/证件号等做脱敏返回。")
    if res["duplicates"]:
        tips.append("对短时间重复的 GET 请求做缓存/合并/防抖；对 POST 确认是否有重复提交风险。")
    if res["uncompressed_large"]:
        tips.append("为大体积 JSON 响应开启 gzip/br 压缩，并评估分页或字段裁剪。")
    if res["missing_cache"] or res["no_cache_assets"]:
        tips.append("为静态资源配置 Cache-Control（带 hash 的文件可长缓存 immutable），并保留 ETag。")
    if res["slowest_ttfb"]:
        tips.append("TTFB 高说明服务端处理慢；耗时高但 TTFB 低说明传输/渲染慢，分别排查。")
    if not tips:
        tips.append("本次抓包未发现明显优化项；可在不同网络环境（弱网/4G/海外网络）再抓一次对比。")
    for i, t in enumerate(tips, 1):
        out.append("%d. %s" % (i, t))
    out.append("")
    return "\n".join(out)


def write_text(path, content, force):
    if path == "-":
        sys.stdout.write(content)
        return
    if os.path.exists(path) and not force:
        sys.stderr.write("错误：输出文件已存在：%s（使用 --force 覆盖）\n" % path)
        sys.exit(1)
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main(argv=None):
    parser = argparse.ArgumentParser(description="HAR 网络抓包体检（性能 + 隐私安全，本地运行不联网）")
    parser.add_argument("--input", required=True, help="HAR 1.2 文件路径")
    parser.add_argument("--out", default="-", help="Markdown 报告输出路径，默认 stdout")
    parser.add_argument("--json-out", default=None, help="可选：结构化 JSON 输出路径")
    parser.add_argument("--top", type=int, default=10, help="各列表展示条数，默认 10（1-50）")
    parser.add_argument("--slow-ms", type=int, default=1000, help="慢请求阈值（毫秒），默认 1000")
    parser.add_argument("--large-kb", type=int, default=512, help="大响应阈值（KB），默认 512")
    parser.add_argument("--dup-window-ms", type=int, default=5000, help="重复请求突发窗口（毫秒），默认 5000")
    parser.add_argument("--max-scan-kb", type=int, default=DEFAULT_MAX_SCAN_KB, help="每个响应体最多扫描多少 KB，默认 64")
    parser.add_argument("--max-total-scan-mb", type=float, default=DEFAULT_MAX_TOTAL_SCAN_MB, help="响应体扫描总预算（MB），默认 16")
    parser.add_argument("--max-file-mb", type=int, default=DEFAULT_MAX_FILE_MB, help="允许的最大 HAR 文件体积（MB），默认 256")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    if not (1 <= args.top <= 50):
        parser.error("--top 取值范围 1-50")
    if args.slow_ms < 0 or args.large_kb < 0 or args.dup_window_ms < 0:
        parser.error("阈值不能为负数")
    if args.max_scan_kb < 1 or args.max_total_scan_mb <= 0 or args.max_file_mb <= 0:
        parser.error("扫描/文件大小参数必须为正数")

    try:
        res = analyze_har(
            args.input, top=args.top, slow_ms=args.slow_ms, large_kb=args.large_kb,
            dup_window_ms=args.dup_window_ms, max_scan_kb=args.max_scan_kb,
            max_file_mb=args.max_file_mb, max_total_scan_mb=args.max_total_scan_mb,
        )
    except HarError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 1
    except (RecursionError, MemoryError) as exc:
        sys.stderr.write("错误：HAR 内容嵌套过深或过大：%s\n" % exc)
        return 1
    except OSError as exc:
        sys.stderr.write("错误：读取失败：%s\n" % exc)
        return 1

    md = render_report(res, top=args.top)
    write_text(args.out, md, args.force)
    if args.json_out:
        write_text(args.json_out, json.dumps(res, ensure_ascii=False, indent=2) + "\n", args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
