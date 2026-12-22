#!/usr/bin/env python3
"""
iOS 多语言文案体检（ios-localization-audit）
--------------------------------------------
扫描 iOS 工程的多语言资源，找出上线前最容易踩坑的文案问题：
  - 缺失翻译（源语言有、目标语言没有的 key）
  - 冗余 key（目标语言有、源语言没有）
  - 空文案
  - 格式占位符不匹配（%@ / %d / %lld / %1$@ 等，严重时运行期崩溃）
  - 复数规则类别缺失（xcstrings variations / .stringsdict）
  - 重复 key（.strings 中同一个 key 出现多次）
  - 与源语言完全相同（疑似漏翻译）
  - String Catalog 翻译状态为 needs_review / new
  - 语法/编码错误（支持 UTF-8 / UTF-16 / 带 BOM 的 .strings）
  - 可选：扫描 Swift 代码中 NSLocalizedString / String(localized:) 引用的 key 是否存在

支持格式：*.lproj/*.strings、*.lproj/*.stringsdict、*.xcstrings（Xcode String Catalog）。
纯 Python 标准库，本地运行，不联网。

用法：
  python3 audit_localization.py --path ./Resources
  python3 audit_localization.py --path ./MyApp --code-dir ./MyApp --out report.md --json-out report.json
  python3 audit_localization.py --path ./Resources --fail-on error
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import sys
from collections import Counter, defaultdict, OrderedDict

VERSION = "1.0.0"
MAX_VALUE_SHOWN = 120
SKIP_DIR_NAMES = {
    ".git", ".svn", ".hg", "Pods", "Carthage", "DerivedData", "build", ".build",
    "node_modules", ".swiftpm", "SourcePackages", "xcuserdata",
}
SKIP_DIR_SUFFIXES = (".xcarchive", ".framework", ".app", ".bundle", ".xcodeproj", ".xcworkspace", ".playground")

SEVERITY_ORDER = {"error": 0, "warning": 1}
RULE_ORDER = {
    "parse_error": 0,
    "format_mismatch": 1,
    "duplicate_key": 2,
    "missing_plural_category": 3,
    "empty_value": 4,
    "code_key_missing": 5,
    "missing_translation": 6,
    "extra_key": 7,
    "untranslated": 8,
    "translation_needs_review": 9,
    "table_not_found": 10,
}
RULE_LABELS = {
    "parse_error": "文件语法/解析错误",
    "format_mismatch": "格式占位符不匹配",
    "duplicate_key": "重复 key",
    "missing_plural_category": "缺少复数类别",
    "empty_value": "空文案",
    "code_key_missing": "代码引用的 key 不存在",
    "missing_translation": "缺失翻译",
    "extra_key": "冗余 key",
    "untranslated": "疑似未翻译",
    "translation_needs_review": "翻译待复核",
    "table_not_found": "代码引用的表不存在",
}

PRINTF_RE = re.compile(
    r"%#@([A-Za-z0-9_]+)@|%(?:(\d+)\$)?([-+ #0']*)(\d+|\*)?(?:\.(\d+|\*))?((?:hh|h|ll|l|q|L|z|t|j)?)([@dDuUxXoOfFeEgGaAcCsSp])"
)
PLURAL_CATEGORIES = {"zero", "one", "two", "few", "many", "other"}
ALLOW_SAME_VALUES = {
    "ok", "vin", "gps", "id", "usb", "ac", "ota", "sim", "pin", "api", "url",
    "sos", "wi-fi", "wifi", "app", "ios", "id+", "suv", "mpv", "nfc", "ble",
}
# 这些语言不使用单数/复数区分（只需要 other 形式）
NO_PLURAL_ONE_LANGS = {"zh", "ja", "ko", "th", "vi", "id", "ms", "lo", "my", "km"}
LANGS_REQUIRING_ONE = {"en", "de", "es", "fr", "it", "pt", "nl", "sv", "da", "nb", "fi", "ca", "ru", "pl", "uk", "cs", "sk", "tr", "el", "he", "ar", "ro", "hu"}

NSLOC_RE = re.compile(r'NSLocalizedString\(\s*"((?:[^"\\]|\\.)*)"')
LOCALIZED_RE = re.compile(r'(?:String\(\s*localized\s*:\s*|LocalizedStringResource\(\s*)"((?:[^"\\]|\\.)*)"')
TABLE_NAME_RE = re.compile(r'(?:tableName|table)\s*:\s*"([^"]+)"')


# ---------------- .strings 解析 ----------------

def read_text_file(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace")
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if len(raw) >= 4 and raw.count(b"\x00") > len(raw) // 4:
        # 无 BOM 的 UTF-16 启发式判断
        if raw[1::2].count(b"\x00") > raw[0::2].count(b"\x00"):
            return raw.decode("utf-16-le", errors="replace")
        return raw.decode("utf-16-be", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


def parse_strings_text(text):
    """解析 old-style .strings。返回 (entries, duplicates, errors)。
    entries: key -> (value, line)；duplicates: [(key, line, first_line)]；errors: [(line, msg)]
    """
    entries = {}
    duplicates = []
    errors = []
    n = len(text)
    i = 0
    line = 1

    def skip_ws_comments():
        nonlocal i, line
        while i < n:
            c = text[i]
            if c == "\n":
                line += 1
                i += 1
            elif c in " \t\r\ufeff":
                i += 1
            elif c == "/" and i + 1 < n and text[i + 1] == "*":
                i += 2
                while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                    if text[i] == "\n":
                        line += 1
                    i += 1
                if i < n:
                    i += 2
            elif c == "/" and i + 1 < n and text[i + 1] == "/":
                while i < n and text[i] != "\n":
                    i += 1
            else:
                break

    def read_quoted():
        nonlocal i, line
        i += 1  # 跳过起始引号
        out = []
        while i < n:
            c = text[i]
            if c == "\\":
                i += 1
                if i >= n:
                    break
                e = text[i]
                if e == "n":
                    out.append("\n")
                    i += 1
                elif e == "t":
                    out.append("\t")
                    i += 1
                elif e == "r":
                    out.append("\r")
                    i += 1
                elif e in ('"', "\\", "'"):
                    out.append(e)
                    i += 1
                elif e in ("u", "U"):
                    hexs = text[i + 1: i + 5]
                    if len(hexs) == 4 and all(h in "0123456789abcdefABCDEF" for h in hexs):
                        try:
                            out.append(chr(int(hexs, 16)))
                        except ValueError:
                            pass
                        i += 5
                    else:
                        out.append(e)
                        i += 1
                else:
                    out.append(e)
                    i += 1
            elif c == '"':
                i += 1
                return "".join(out), None
            elif c == "\n":
                line += 1
                i += 1
                return "".join(out), "字符串未闭合（缺少结束引号）"
            else:
                out.append(c)
                i += 1
        return "".join(out), "字符串未闭合"

    def read_value():
        nonlocal i, line
        skip_ws_comments()
        if i >= n:
            return None, "缺少值"
        if text[i] == '"':
            return read_quoted()
        start = i
        while i < n and text[i] not in ";\n":
            i += 1
        tok = text[start:i].strip()
        if not tok:
            return None, "缺少值"
        return tok, None

    while True:
        skip_ws_comments()
        if i >= n:
            break
        if text[i] == ";":
            i += 1
            continue
        start_line = line
        err = None
        if text[i] == '"':
            key, err = read_quoted()
        else:
            start = i
            while i < n and text[i] not in "=\n;":
                i += 1
            key = text[start:i].strip()
        if err:
            errors.append((start_line, err))
        skip_ws_comments()
        if i >= n or text[i] != "=":
            if key or i < n:
                errors.append((line, "缺少 '='（key: %s）" % (key[:40] or "(空)")))
            while i < n and text[i] not in ";\n":
                i += 1
            continue
        i += 1
        val, verr = read_value()
        if verr:
            errors.append((line, verr))
        # 只在同一行内查找分号；不跳过换行，这样缺失分号（包括 EOF 前）也能定位
        while i < n and text[i] in " \t\r":
            i += 1
        if i < n and text[i] == ";":
            i += 1
        else:
            errors.append((line, "缺少 ';'"))
        if val is None:
            val = ""
        if key in entries:
            duplicates.append((key, start_line, entries[key][1]))
        else:
            entries[key] = (val, start_line)
    return entries, duplicates, errors


# ---------------- xcstrings / stringsdict 解析 ----------------

def _xc_loc_values(loc):
    values = []
    su = loc.get("stringUnit")
    if isinstance(su, dict):
        values.append({"variant": "", "value": str(su.get("value", "")), "state": su.get("state")})
    variations = loc.get("variations")
    if isinstance(variations, dict):
        for vtype, buckets in variations.items():
            if not isinstance(buckets, dict):
                continue
            for cat, bucket in buckets.items():
                if not isinstance(bucket, dict):
                    continue
                bsu = bucket.get("stringUnit")
                if isinstance(bsu, dict):
                    values.append(
                        {
                            "variant": "%s.%s" % (vtype, cat),
                            "value": str(bsu.get("value", "")),
                            "state": bsu.get("state"),
                        }
                    )
    if not values:
        values.append({"variant": "", "value": "", "state": None})
    return values


def parse_xcstrings_file(path, display_path):
    errors = []
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (ValueError, OSError, RecursionError) as exc:
        return None, [("%s" % display_path, None, "xcstrings JSON 解析失败：%s" % exc)]
    if not isinstance(data, dict) or not isinstance(data.get("strings"), dict):
        return None, [(display_path, None, "xcstrings 缺少 strings 对象")]
    source = data.get("sourceLanguage") if isinstance(data.get("sourceLanguage"), str) else "en"
    entries = defaultdict(dict)
    for key, obj in data["strings"].items():
        if not isinstance(obj, dict):
            continue
        extraction_state = obj.get("extractionState")
        locs = obj.get("localizations")
        if not isinstance(locs, dict) or not locs:
            # 仅定义 key（源语言值即 key）
            entries[source][key] = {
                "values": [{"variant": "", "value": key, "state": "key_only"}],
                "file": display_path,
                "line": None,
                "extraction_state": extraction_state,
                "key_only": True,
            }
            continue
        for lang, loc in locs.items():
            if not isinstance(loc, dict):
                continue
            entries[lang][key] = {
                "values": _xc_loc_values(loc),
                "file": display_path,
                "line": None,
                "extraction_state": extraction_state,
                "key_only": False,
            }
        if source not in locs:
            entries[source][key] = {
                "values": [{"variant": "", "value": key, "state": "key_only"}],
                "file": display_path,
                "line": None,
                "extraction_state": extraction_state,
                "key_only": True,
            }
    languages = sorted(entries.keys())
    return {
        "name": os.path.splitext(os.path.basename(path))[0],
        "kind": "xcstrings",
        "label": display_path,
        "source_language": source,
        "languages": languages,
        "entries": {lang: dict(d) for lang, d in entries.items()},
        "duplicates": [],
        "parse_errors": errors,
    }, []


def parse_stringsdict_file(path, display_path, lang):
    """解析 .stringsdict。返回 entries: key -> entry，或 errors。"""
    entries = {}
    errors = []
    try:
        with open(path, "rb") as fh:
            data = plistlib.load(fh)
    except Exception as exc:  # noqa: BLE001
        return {}, [(display_path, None, "stringsdict 解析失败：%s" % exc)]
    if not isinstance(data, dict):
        return {}, [(display_path, None, "stringsdict 顶层不是字典")]
    for key, obj in data.items():
        if not isinstance(obj, dict):
            continue
        values = []
        fmt = obj.get("NSStringLocalizedFormatKey")
        if isinstance(fmt, str):
            values.append({"variant": "", "value": fmt, "state": None})
        for k2, v2 in obj.items():
            if k2 == "NSStringLocalizedFormatKey" or not isinstance(v2, dict):
                continue
            for cat, v in v2.items():
                if cat.startswith("NSString"):
                    continue
                if isinstance(v, str):
                    values.append({"variant": "%s.%s" % (k2, cat), "value": v, "state": None})
        if not values:
            values.append({"variant": "", "value": "", "state": None})
        entries[key] = {"values": values, "file": display_path, "line": None, "extraction_state": None, "key_only": False}
    return entries, errors


# ---------------- 发现文件 ----------------

def _should_skip_dir(name):
    if name in SKIP_DIR_NAMES:
        return True
    if name.startswith("."):
        return True
    return name.endswith(SKIP_DIR_SUFFIXES)


def discover(path):
    found = {"strings": [], "xcstrings": [], "stringsdict": []}
    if os.path.isfile(path):
        low = path.lower()
        if low.endswith(".xcstrings"):
            found["xcstrings"].append(path)
        elif low.endswith(".strings"):
            found["strings"].append(path)
        elif low.endswith(".stringsdict"):
            found["stringsdict"].append(path)
        else:
            raise ValueError("不支持的文件类型：%s（支持 .strings / .stringsdict / .xcstrings / 目录）" % path)
        return found
    if not os.path.isdir(path):
        raise ValueError("路径不存在：%s" % path)
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(d for d in dirnames if not _should_skip_dir(d))
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            low = fn.lower()
            if low.endswith(".xcstrings"):
                found["xcstrings"].append(full)
            elif low.endswith(".strings") and dirpath.endswith(".lproj"):
                found["strings"].append(full)
            elif low.endswith(".stringsdict") and dirpath.endswith(".lproj"):
                found["stringsdict"].append(full)
    return found


def rel_display(file_path, root):
    if root and os.path.isdir(root):
        try:
            return os.path.relpath(file_path, root)
        except ValueError:
            return os.path.basename(file_path)
    return os.path.basename(file_path)


def infer_source_lang(languages):
    for cand in ("en", "Base", "zh-Hans", "zh_CN"):
        if cand in languages:
            return cand
    return sorted(languages)[0] if languages else "en"


# ---------------- 格式占位符 ----------------

def extract_format_specs(text):
    if not isinstance(text, str) or "%" not in text:
        return []
    cleaned = text.replace("%%", "")
    specs = []
    for m in PRINTF_RE.finditer(cleaned):
        if m.group(1):
            # stringsdict / xcstrings 的命名占位符 %#@count@，按整个变量名比较
            specs.append((None, "named:" + m.group(1)))
            continue
        pos = int(m.group(2)) if m.group(2) else None
        length = m.group(6) or ""
        conv = m.group(7)
        if conv in "diuU":
            conv_n = "d"
        elif conv in "xXo":
            conv_n = conv.lower()
        elif conv in "fFeEgGaA":
            conv_n = "f"
        else:
            conv_n = conv
        specs.append((pos, length + conv_n))
    return specs


def _build_position_type_map(specs):
    mapping = {}
    for idx, (p, t) in enumerate(specs, 1):
        pos = p if p is not None else idx
        if pos in mapping and mapping[pos] != t:
            return None, "位置参数 #%d 对应了不同类型（%s / %s）" % (pos, mapping[pos], t)
        mapping[pos] = t
    nums = [p for p, _ in specs if p is not None]
    if nums and (min(nums) < 1 or max(nums) > len(specs)):
        return None, "位置参数编号超出范围：%s" % nums
    return mapping, None


def format_problem(source_text, target_text):
    s_specs = extract_format_specs(source_text)
    t_specs = extract_format_specs(target_text)
    if not s_specs and not t_specs:
        return None
    if len(s_specs) != len(t_specs):
        return "占位符数量不同：源 %d 个，目标 %d 个" % (len(s_specs), len(t_specs))
    s_pos = any(p is not None for p, _ in s_specs)
    t_pos = any(p is not None for p, _ in t_specs)
    if not s_pos and not t_pos:
        s_types = [t for _, t in s_specs]
        t_types = [t for _, t in t_specs]
        if s_types != t_types:
            return "占位符顺序或类型不同：源 %s，目标 %s" % (
                " ".join("%" + t for t in s_types),
                " ".join("%" + t for t in t_types),
            )
        return None
    # 任一侧使用了位置参数：按「参数序号 → 类型」逐位比较，允许同类型重排，禁止类型错位
    s_map, s_err = _build_position_type_map(s_specs)
    if s_err:
        return "源语言：" + s_err
    t_map, t_err = _build_position_type_map(t_specs)
    if t_err:
        return "目标语言：" + t_err
    for pos in sorted(set(s_map) | set(t_map)):
        a = s_map.get(pos, "(缺)")
        b = t_map.get(pos, "(缺)")
        if a != b:
            return "位置参数 #%d 类型不匹配：源 %%%s，目标 %%%s" % (pos, a, b)
    return None


def looks_untranslated(source_value, target_value):
    if not isinstance(source_value, str) or not isinstance(target_value, str):
        return False
    s = source_value.strip()
    t = target_value.strip()
    if not s or s != t:
        return False
    if len(s) <= 3:
        return False
    if not any(ch.isalpha() for ch in s):
        return False
    if s.lower() in ALLOW_SAME_VALUES:
        return False
    return True


def clip_value(v, limit=MAX_VALUE_SHOWN):
    if v is None:
        return None
    s = str(v).replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    if len(s) > limit:
        return s[: limit - 1] + "…"
    return s


def plural_categories(variants, kind):
    """从变体名提取复数类别。xcstrings 形如 plural.one；stringsdict 形如 count.one。"""
    cats = set()
    for v in variants:
        if not isinstance(v, str) or "." not in v:
            continue
        prefix, cat = v.rsplit(".", 1)
        if cat not in PLURAL_CATEGORIES:
            continue
        if kind == "xcstrings" and prefix != "plural":
            continue
        cats.add(cat)
    return cats


# ---------------- 核心分析 ----------------

def build_tables(files, root, source_lang_arg, top):
    tables = []
    findings = []

    def add_finding(severity, rule, language, table, key, message, file=None, line=None,
                    source_value=None, target_value=None, variant=None):
        findings.append(
            {
                "severity": severity,
                "rule": rule,
                "language": language,
                "table": table,
                "key": key,
                "variant": variant,
                "file": file,
                "line": line,
                "message": message,
                "source_value": clip_value(source_value),
                "target_value": clip_value(target_value),
            }
        )

    # ---- .strings 分组 ----
    strings_groups = defaultdict(dict)  # table_name -> {lang: [files]}
    for f in files["strings"]:
        parent = os.path.basename(os.path.dirname(f))
        lang = parent[:-6] if parent.endswith(".lproj") else "unknown"
        table_name = os.path.basename(f)[:-8] or "Localizable"
        strings_groups[table_name].setdefault(lang, []).append(f)

    # 全局源语言推断（针对 .strings / .stringsdict）
    all_lproj_langs = set()
    for f in files["strings"] + files["stringsdict"]:
        parent = os.path.basename(os.path.dirname(f))
        if parent.endswith(".lproj"):
            all_lproj_langs.add(parent[:-6])
    global_source = source_lang_arg or infer_source_lang(all_lproj_langs)

    for table_name in sorted(strings_groups):
        lang_files = strings_groups[table_name]
        langs = sorted(lang_files.keys())
        if source_lang_arg:
            source = source_lang_arg if source_lang_arg in lang_files else infer_source_lang(langs)
        else:
            source = global_source if global_source in lang_files else infer_source_lang(langs)
        entries = {}
        label = "%s.strings" % table_name
        for lang in langs:
            merged = {}
            for f in sorted(lang_files[lang]):
                text = read_text_file(f)
                parsed, dups, errs = parse_strings_text(text)
                display = rel_display(f, root)
                for ln, msg in errs:
                    add_finding("error", "parse_error", lang, table_name, "", msg, file=display, line=ln)
                for key, ln, first_ln in dups:
                    add_finding("error", "duplicate_key", lang, table_name, key,
                                "重复 key：首次出现在第 %d 行，本次出现在第 %d 行（后者可能覆盖前者）" % (first_ln, ln),
                                file=display, line=ln)
                for key, (val, ln) in parsed.items():
                    if key in merged:
                        add_finding("error", "duplicate_key", lang, table_name, key,
                                    "同一语言多个文件中出现重复 key（%s）" % display,
                                    file=display, line=ln)
                        continue
                    merged[key] = {"values": [{"variant": "", "value": val, "state": None}], "file": display, "line": ln}
            entries[lang] = merged
        tables.append(
            {
                "name": table_name,
                "kind": "strings",
                "label": label,
                "source_language": source,
                "languages": langs,
                "entries": entries,
                "duplicates": [],
                "parse_errors": [],
            }
        )

    # ---- .stringsdict 分组 ----
    sdict_groups = defaultdict(dict)
    for f in files["stringsdict"]:
        parent = os.path.basename(os.path.dirname(f))
        lang = parent[:-6] if parent.endswith(".lproj") else "unknown"
        table_name = os.path.basename(f)[:-12] or "Localizable"
        sdict_groups[table_name].setdefault(lang, []).append(f)
    for table_name in sorted(sdict_groups):
        lang_files = sdict_groups[table_name]
        langs = sorted(lang_files.keys())
        source = global_source if global_source in lang_files else infer_source_lang(langs)
        entries = {}
        for lang in langs:
            merged = {}
            for f in sorted(lang_files[lang]):
                display = rel_display(f, root)
                parsed, errs = parse_stringsdict_file(f, display, lang)
                for fp, ln, msg in errs:
                    add_finding("error", "parse_error", lang, table_name, "", msg, file=fp, line=ln)
                merged.update(parsed)
            entries[lang] = merged
        tables.append(
            {
                "name": table_name,
                "kind": "stringsdict",
                "label": "%s.stringsdict" % table_name,
                "source_language": source,
                "languages": langs,
                "entries": entries,
                "duplicates": [],
                "parse_errors": [],
            }
        )

    # ---- .xcstrings ----
    for f in sorted(files["xcstrings"]):
        display = rel_display(f, root)
        table, errs = parse_xcstrings_file(f, display)
        if table is None:
            for fp, ln, msg in errs:
                add_finding("error", "parse_error", None, os.path.splitext(os.path.basename(f))[0], "", msg, file=fp, line=ln)
            continue
        if source_lang_arg and source_lang_arg in table["languages"]:
            table["source_language"] = source_lang_arg
        table["label"] = display
        tables.append(table)

    # ---- 逐表检查 ----
    for table in tables:
        tname = table["name"]
        kind = table["kind"]
        tlabel = table["label"]
        source = table["source_language"]
        entries = table["entries"]
        langs = table["languages"]
        if source not in entries:
            if langs:
                source = infer_source_lang(langs)
                table["source_language"] = source
            else:
                continue
        src_entries = entries.get(source, {})

        # 源语言自身检查：空值与状态
        for key, se in src_entries.items():
            all_vals = se["values"]
            if all((not str(v["value"]).strip()) for v in all_vals):
                add_finding("error", "empty_value", source, tname, key, "源语言文案为空",
                            file=se.get("file"), line=se.get("line"), source_value="", target_value="")
            if se.get("extraction_state") == "stale":
                add_finding("warning", "translation_needs_review", source, tname, key,
                            "String Catalog 标记该 key 为 stale（可能已废弃）", file=se.get("file"))

        # 目标语言检查
        for lang in langs:
            if lang == source:
                continue
            target_entries = entries.get(lang, {})
            # 缺失翻译
            for key in src_entries:
                if key not in target_entries:
                    se = src_entries[key]
                    src_val = se["values"][0]["value"] if se["values"] else ""
                    add_finding("error", "missing_translation", lang, tname, key,
                                "缺少该语言的翻译（源语言 %s）" % source,
                                file=se.get("file") or tlabel, source_value=src_val, target_value=None)
            # 冗余 key
            for key in target_entries:
                if key not in src_entries:
                    te = target_entries[key]
                    tval = te["values"][0]["value"] if te["values"] else ""
                    add_finding("warning", "extra_key", lang, tname, key,
                                "源语言 %s 中不存在该 key（冗余/过期）" % source,
                                file=te.get("file"), line=te.get("line"), source_value=None, target_value=tval)
            # 逐 key 检查
            for key in src_entries:
                if key not in target_entries:
                    continue
                se = src_entries[key]
                te = target_entries[key]
                s_vals = se["values"]
                t_vals = te["values"]
                # 空文案
                if all((not str(v["value"]).strip()) for v in t_vals):
                    add_finding("error", "empty_value", lang, tname, key, "目标语言文案为空",
                                file=te.get("file"), line=te.get("line"),
                                source_value=s_vals[0]["value"] if s_vals else None, target_value="")
                    continue
                # 翻译状态（xcstrings）
                if kind == "xcstrings":
                    states = set(v.get("state") for v in t_vals if v.get("state"))
                    if "needs_review" in states or "new" in states:
                        st = "needs_review" if "needs_review" in states else "new"
                        add_finding("warning", "translation_needs_review", lang, tname, key,
                                    "String Catalog 翻译状态为 %s" % st,
                                    file=te.get("file"), source_value=s_vals[0]["value"] if s_vals else None,
                                    target_value=t_vals[0]["value"] if t_vals else None)
                # 复数类别检查（xcstrings: plural.one；stringsdict: count.one）
                s_variants = {v["variant"]: v["value"] for v in s_vals if v.get("variant")}
                t_variants = {v["variant"]: v["value"] for v in t_vals if v.get("variant")}
                s_cats = plural_categories(s_variants, kind)
                t_cats = plural_categories(t_variants, kind)
                if s_cats:
                    base_lang = re.split(r"[-_]", lang)[0].lower()
                    if "other" in s_cats and "other" not in t_cats:
                        add_finding("error", "missing_plural_category", lang, tname, key,
                                    "缺少复数类别 plural.other",
                                    file=te.get("file"), source_value=s_vals[0]["value"] if s_vals else None,
                                    target_value=t_vals[0]["value"] if t_vals else None)
                    if "one" in s_cats and "one" not in t_cats and base_lang in LANGS_REQUIRING_ONE:
                        add_finding("error", "missing_plural_category", lang, tname, key,
                                    "缺少复数类别 plural.one（语言 %s 需要单数形式）" % lang,
                                    file=te.get("file"), source_value=s_vals[0]["value"] if s_vals else None,
                                    target_value=t_vals[0]["value"] if t_vals else None)
                    for cat in sorted(s_cats - t_cats - {"other", "one"}):
                        add_finding("warning", "missing_plural_category", lang, tname, key,
                                    "缺少复数类别 plural.%s" % cat, file=te.get("file"))
                # 格式占位符检查
                s_main = s_vals[0]["value"] if s_vals else ""
                s_other = next(
                    (val for vn, val in s_variants.items() if vn.rsplit(".", 1)[-1] == "other"),
                    s_main,
                )
                checked_pairs = set()
                for tv in t_vals:
                    variant = tv.get("variant", "")
                    if variant in s_variants:
                        sv = s_variants[variant]
                    elif variant:
                        sv = s_other
                    else:
                        sv = s_main
                    problem = format_problem(sv, tv["value"])
                    if problem:
                        sig = (variant, problem)
                        if sig in checked_pairs:
                            continue
                        checked_pairs.add(sig)
                        add_finding("error", "format_mismatch", lang, tname, key,
                                    problem + ("（%s）" % variant if variant else ""),
                                    file=te.get("file"), source_value=sv, target_value=tv["value"], variant=variant or None)
                # 疑似未翻译：优先比较同名变体（如 plural.other / count.other）；纯单值条目比较主值
                s_main = s_vals[0]["value"] if s_vals else ""
                t_main = t_vals[0]["value"] if t_vals else ""
                if s_variants or t_variants:
                    common_variants = sorted(set(s_variants) & set(t_variants))
                    for vname in common_variants:
                        if looks_untranslated(s_variants[vname], t_variants[vname]):
                            add_finding("warning", "untranslated", lang, tname, key,
                                        "目标语言文案与源语言 %s 完全相同，疑似漏翻译（%s）" % (source, vname),
                                        file=te.get("file"), line=te.get("line"),
                                        source_value=s_variants[vname], target_value=t_variants[vname], variant=vname)
                            break
                elif looks_untranslated(s_main, t_main):
                    add_finding("warning", "untranslated", lang, tname, key,
                                "目标语言文案与源语言 %s 完全相同，疑似漏翻译" % source,
                                file=te.get("file"), line=te.get("line"),
                                source_value=s_main, target_value=t_main)

    if not all_lproj_langs and tables and not source_lang_arg:
        # 只有 .xcstrings 时，全局基准语言取文件内置 sourceLanguage
        global_source = tables[0]["source_language"]
    tables.sort(key=lambda t: (t["kind"], t["name"], t["label"]))
    return tables, findings, global_source


def _call_span(text, start):
    """从调用起始位置截取到配对的右括号（考虑字符串字面量），最多 2000 字符。"""
    n = len(text)
    limit = min(n, start + 2000)
    depth = 0
    in_str = False
    i = start
    while i < limit:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return text[start: i + 1]
        i += 1
    return text[start:limit]


def scan_code(code_dir, tables, root):
    """扫描 Swift 代码中的本地化 key 引用，检查是否存在于默认/指定表中。"""
    findings = []
    if not code_dir:
        return findings
    if not os.path.isdir(code_dir):
        findings.append({
            "severity": "warning", "rule": "table_not_found", "language": "代码",
            "table": "", "key": "", "variant": None, "file": code_dir, "line": None,
            "message": "代码目录不存在：%s" % code_dir, "source_value": None, "target_value": None,
        })
        return findings
    # 表名 -> 源语言 key 集合
    table_keys = defaultdict(set)
    table_sources = {}
    table_files = {}
    for t in tables:
        keys = set(t["entries"].get(t["source_language"], {}).keys())
        table_keys[t["name"]].update(keys)
        table_sources.setdefault(t["name"], set()).add(t["source_language"])
        table_files.setdefault(t["name"], set()).add(t["label"])
    missing_tables_reported = set()
    swift_files = []
    for dirpath, dirnames, filenames in os.walk(code_dir):
        dirnames[:] = sorted(d for d in dirnames if not _should_skip_dir(d))
        for fn in sorted(filenames):
            if fn.endswith(".swift"):
                swift_files.append(os.path.join(dirpath, fn))
    for f in swift_files:
        try:
            text = read_text_file(f)
        except OSError:
            continue
        display = rel_display(f, code_dir)
        if root and os.path.isdir(root):
            try:
                display = os.path.relpath(f, root)
            except ValueError:
                pass
        refs = []
        for m in NSLOC_RE.finditer(text):
            window = _call_span(text, m.start())
            tm = TABLE_NAME_RE.search(window)
            refs.append((m, tm.group(1) if tm else "Localizable"))
        for m in LOCALIZED_RE.finditer(text):
            window = _call_span(text, m.start())
            tm = TABLE_NAME_RE.search(window)
            refs.append((m, tm.group(1) if tm else "Localizable"))
        for m, tname in refs:
            key = m.group(1).replace('\\"', '"')
            if not key:
                continue
            line = text.count("\n", 0, m.start()) + 1
            if tname not in table_keys:
                sig = (tname, display)
                if tname not in missing_tables_reported:
                    missing_tables_reported.add(tname)
                    findings.append({
                        "severity": "warning", "rule": "table_not_found", "language": "代码",
                        "table": tname, "key": "", "variant": None, "file": display, "line": line,
                        "message": "代码引用了表 tableName=\"%s\"，但未找到对应的多语言资源文件" % tname,
                        "source_value": None, "target_value": None,
                    })
                continue
            if key not in table_keys[tname]:
                findings.append({
                    "severity": "error", "rule": "code_key_missing", "language": "代码",
                    "table": tname, "key": key, "variant": None, "file": display, "line": line,
                    "message": "代码引用的 key 在表 %s 的源语言中不存在（拼写错误或漏加文案）" % tname,
                    "source_value": None, "target_value": None,
                })
    return findings


# ---------------- 报告 ----------------

def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def summarize(tables, findings):
    by_sev = Counter(f["severity"] for f in findings)
    by_lang = defaultdict(lambda: {"error": 0, "warning": 0})
    by_rule = Counter()
    for f in findings:
        lang = f["language"] or "(未指定)"
        by_lang[lang][f["severity"]] += 1
        by_rule[f["rule"]] += 1
    return {
        "errors": by_sev.get("error", 0),
        "warnings": by_sev.get("warning", 0),
        "total": len(findings),
        "by_language": {k: dict(v) for k, v in sorted(by_lang.items())},
        "by_rule": dict(by_rule.most_common()),
    }


def render_report(path, tables, findings, global_source, summary, top=30):
    out = []
    out.append("# iOS 多语言文案体检报告")
    out.append("")
    all_langs = set()
    for t in tables:
        all_langs.update(t["languages"])
    out.append("- 扫描路径：`%s`" % _esc(path))
    out.append("- 资源表：%d 个 ｜ 语言：%d 种（%s）" % (
        len(tables), len(all_langs), ", ".join(sorted(all_langs)[:12]) + ("…" if len(all_langs) > 12 else "")
    ))
    out.append("- 基准（源）语言：`%s`" % global_source)
    out.append("- 检查结果：❌ **%d** 个错误 ｜ ⚠️ **%d** 个警告" % (summary["errors"], summary["warnings"]))
    out.append("")

    # 总览
    out.append("## 体检结论（按语言）")
    out.append("")
    if not findings:
        out.append("✅ 未发现缺失翻译、占位符不匹配、重复 key 等问题。")
        out.append("")
    else:
        out.append("| 语言 | 错误 | 警告 |")
        out.append("|------|------|------|")
        for lang in sorted(summary["by_language"]):
            v = summary["by_language"][lang]
            out.append("| %s | %d | %d |" % (_esc(lang), v["error"], v["warning"]))
        out.append("")
        out.append("| 问题类型 | 数量 |")
        out.append("|----------|------|")
        for rule, cnt in summary["by_rule"].items():
            out.append("| %s (`%s`) | %d |" % (RULE_LABELS.get(rule, rule), rule, cnt))
        out.append("")

    # 优先级建议
    out.append("## 优先修复建议")
    out.append("")
    tips = []
    by_rule = summary["by_rule"]
    if by_rule.get("format_mismatch"):
        tips.append("**格式占位符不匹配（%d）**：运行期可能崩溃或显示错乱，最高优先级修复；确保各语言占位符类型/数量一致，语序调整请使用位置参数（如 `%%1$@`）。" % by_rule["format_mismatch"])
    if by_rule.get("parse_error"):
        tips.append("**文件解析错误（%d）**：先修复语法/编码问题，否则对应文案不会生效。" % by_rule["parse_error"])
    if by_rule.get("duplicate_key"):
        tips.append("**重复 key（%d）**：同一语言中重复定义会导致实际生效值不确定，删除多余的一条。" % by_rule["duplicate_key"])
    if by_rule.get("missing_plural_category"):
        tips.append("**缺少复数类别（%d）**：补齐 `plural.other` / `plural.one` 等变体，避免运行时回退错乱。" % by_rule["missing_plural_category"])
    if by_rule.get("empty_value"):
        tips.append("**空文案（%d）**：补全翻译或确认是否需要删除该 key。" % by_rule["empty_value"])
    if by_rule.get("code_key_missing"):
        tips.append("**代码引用的 key 不存在（%d）**：核对拼写、表名，或补齐源语言文案。" % by_rule["code_key_missing"])
    if by_rule.get("missing_translation"):
        tips.append("**缺失翻译（%d）**：按语言把缺失 key 发给翻译/产品补齐。" % by_rule["missing_translation"])
    if by_rule.get("untranslated"):
        tips.append("**疑似未翻译（%d）**：目标语言与源语言完全相同，人工确认是否为专有名词；不是则补翻译。" % by_rule["untranslated"])
    if by_rule.get("extra_key"):
        tips.append("**冗余 key（%d）**：源语言已无对应 key，确认是否废弃后清理。" % by_rule["extra_key"])
    if by_rule.get("translation_needs_review"):
        tips.append("**翻译待复核（%d）**：String Catalog 中标记为 needs_review / new / stale，安排复核。" % by_rule["translation_needs_review"])
    if not tips:
        tips.append("当前多语言资源健康；建议每次发版前运行本脚本并接入 CI。")
    for i, t in enumerate(tips, 1):
        out.append("%d. %s" % (i, t))
    out.append("")

    # 明细
    sorted_findings = sorted(
        findings,
        key=lambda f: (
            SEVERITY_ORDER.get(f["severity"], 9),
            RULE_ORDER.get(f["rule"], 99),
            f["language"] or "",
            f["table"] or "",
            f["key"] or "",
            f["file"] or "",
            f["line"] or 0,
        ),
    )
    for severity, title in (("error", "错误明细"), ("warning", "警告明细")):
        items = [f for f in sorted_findings if f["severity"] == severity]
        out.append("## %s（%d）" % (title, len(items)))
        out.append("")
        if not items:
            out.append("无。")
            out.append("")
            continue
        shown = items[:top]
        for f in shown:
            loc = ""
            if f.get("file"):
                loc = f["file"] + (":%d" % f["line"] if f.get("line") else "")
            where = " · ".join(x for x in [f["language"] or "", "`%s`" % f["table"] if f["table"] else "", "`%s`" % f["key"] if f["key"] else ""] if x)
            head = "- [%s] %s" % (f["rule"], where)
            if loc:
                head += "（`%s`）" % _esc(loc)
            head += "：%s" % f["message"]
            out.append(head)
            if f.get("source_value") is not None or f.get("target_value") is not None:
                sv = f.get("source_value")
                tv = f.get("target_value")
                out.append("  - 源：`%s` → 目标：`%s`" % (
                    _esc(sv) if sv is not None else "(无)",
                    _esc(tv) if tv is not None else "(缺失)",
                ))
        if len(items) > len(shown):
            out.append("")
            out.append("其余 %d 条%s见 JSON 输出或调大 `--top`。" % (len(items) - len(shown), "错误" if severity == "error" else "警告"))
        out.append("")

    # 表总览
    out.append("## 资源表总览")
    out.append("")
    if not tables:
        out.append("未发现多语言资源文件。")
        out.append("")
    else:
        out.append("| 表 | 类型 | 源语言 | 语言数 | 源语言 key 数 |")
        out.append("|----|------|--------|--------|---------------|")
        for t in tables:
            src = t["source_language"]
            key_count = len(t["entries"].get(src, {}))
            out.append("| `%s` | %s | %s | %d | %d |" % (
                _esc(t["label"]), t["kind"], _esc(src), len(t["languages"]), key_count
            ))
        out.append("")

    out.append("## 使用说明")
    out.append("")
    out.append("- 基准语言：`.strings` 优先 `--source-lang`，否则按 en → Base → zh-Hans 推断；`.xcstrings` 使用文件内 `sourceLanguage`")
    out.append("- 支持 `.strings`（UTF-8 / UTF-16 / 带 BOM）、`.stringsdict`、`.xcstrings`")
    out.append("- 默认跳过 `Pods/`、`Carthage/`、`DerivedData/`、`build/`、`*.framework` 等第三方/构建目录")
    out.append("- CI 接入：`--fail-on error` 或 `--fail-on warning`，有问题时退出码为 2")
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
    parser = argparse.ArgumentParser(description="iOS 多语言文案体检（.strings / .stringsdict / .xcstrings + Swift 代码引用检查，本地运行不联网）")
    parser.add_argument("--path", required=True, help="项目目录 / 资源目录 / .lproj 父目录 / .strings / .stringsdict / .xcstrings 文件")
    parser.add_argument("--source-lang", default=None, help="基准（源）语言，例如 en 或 zh-Hans；不传则自动推断")
    parser.add_argument("--code-dir", default=None, help="可选：Swift 源码目录，检查 NSLocalizedString / String(localized:) 引用的 key 是否存在")
    parser.add_argument("--out", default="-", help="Markdown 报告输出路径，默认 stdout")
    parser.add_argument("--json-out", default=None, help="可选：结构化 JSON 输出路径")
    parser.add_argument("--top", type=int, default=30, help="每类明细最多展示条数，默认 30（1-500）")
    parser.add_argument("--fail-on", choices=["error", "warning"], default=None, help="发现对应级别及以上问题时退出码为 2（用于 CI）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    if not (1 <= args.top <= 500):
        parser.error("--top 取值范围 1-500")
    if not os.path.exists(args.path):
        sys.stderr.write("错误：路径不存在：%s\n" % args.path)
        return 1

    try:
        files = discover(args.path)
    except ValueError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 1
    total_files = sum(len(v) for v in files.values())
    if total_files == 0:
        sys.stderr.write("错误：未找到任何多语言资源文件（.strings / .stringsdict / .xcstrings）。\n")
        return 1

    root = args.path if os.path.isdir(args.path) else os.path.dirname(args.path)
    tables, findings, global_source = build_tables(files, root, args.source_lang, args.top)
    code_findings = scan_code(args.code_dir, tables, root)
    findings.extend(code_findings)
    summary = summarize(tables, findings)

    md = render_report(args.path, tables, findings, global_source, summary, top=args.top)
    write_text(args.out, md, args.force)
    if args.json_out:
        data = {
            "version": VERSION,
            "path": args.path,
            "source_language": global_source,
            "languages": sorted({l for t in tables for l in t["languages"]}),
            "tables": [
                {
                    "name": t["name"], "kind": t["kind"], "label": t["label"],
                    "source_language": t["source_language"], "languages": t["languages"],
                    "key_count": len(t["entries"].get(t["source_language"], {})),
                }
                for t in tables
            ],
            "summary": summary,
            "findings": findings,
        }
        write_text(args.json_out, json.dumps(data, ensure_ascii=False, indent=2) + "\n", args.force)

    if args.fail_on == "error" and summary["errors"] > 0:
        return 2
    if args.fail_on == "warning" and (summary["errors"] > 0 or summary["warnings"] > 0):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
