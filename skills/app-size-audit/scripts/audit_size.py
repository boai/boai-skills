#!/usr/bin/env python3
"""
App 包体积体检（app-size-audit）
--------------------------------
输入 .ipa / .apk / .app / .xcarchive / 普通目录，输出：
  - 总体积、分类体积构成、Top 大文件
  - 框架 / ABI / 本地化 分布
  - 重复文件检测（浪费空间）
  - 调试符号残留、大图等可优化项
  - 两个版本对比（--compare），定位新增/变大/删除的文件
  - 体积预算判定（--budget-mb，可配合 --fail-over-budget 用于 CI）

设计约束：
  - 纯 Python 标准库，不联网
  - 只读取 zip 目录元数据，不解压到磁盘，避免 zip 路径穿越风险
  - 流式读取，内存占用与文件数线性、与包体积基本无关
  - 对超大单文件不计算哈希，重复文件先用 size(+CRC) 分组再确认

用法：
  python3 audit_size.py DemoCarApp.ipa
  python3 audit_size.py DemoCarApp-1.1.ipa --compare DemoCarApp-1.0.ipa --out compare.md
  python3 audit_size.py app-release.apk --budget-mb 80 --fail-over-budget
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import sys
import zipfile
from collections import OrderedDict, defaultdict

VERSION = "1.0.0"
MIN_DUP_SIZE = 1024  # 小于 1KB 的文件不参与重复检测，避免噪音
LARGE_IMAGE_BYTES = 200 * 1024
MAX_PLIST_BYTES = 1024 * 1024  # Info.plist 读取上限，防止压缩炸弹

IOS_LABELS = OrderedDict(
    [
        ("main_binary", "主二进制"),
        ("frameworks", "动态框架"),
        ("swift_runtime", "Swift 运行时库"),
        ("extensions", "App 扩展"),
        ("asset_catalog", "资源目录（Assets.car）"),
        ("localization", "本地化资源"),
        ("images", "图片"),
        ("ui_resources", "界面资源"),
        ("fonts", "字体"),
        ("media", "音视频"),
        ("debug_symbols", "调试符号（可裁剪）"),
        ("metadata", "元数据与签名"),
        ("other", "其他"),
        ("payload_extra", "Payload 之外"),
    ]
)
ANDROID_LABELS = OrderedDict(
    [
        ("dex", "Dex 代码"),
        ("native_libs", "原生库（.so）"),
        ("resources", "res 资源"),
        ("assets", "assets 资源"),
        ("resources_arsc", "资源索引（resources.arsc）"),
        ("metadata", "元数据与签名"),
        ("other", "其他"),
    ]
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".webp", ".gif", ".pdf", ".bmp", ".tiff"}
FONT_EXTS = {".ttf", ".otf", ".ttc", ".woff", ".woff2"}
MEDIA_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".caf", ".flac", ".mp4", ".mov", ".m4v", ".webm", ".avi"}
UI_EXTS = {".nib", ".storyboardc", ".xib", ".storyboard"}
DEBUG_EXTS = {".swiftmodule", ".swiftdoc", ".swiftinterface", ".swiftsourceinfo", ".swiftabi", ".dylib.dsym", ".dSYM", ".map"}


class AuditError(Exception):
    pass


def human(n):
    """字节数转可读字符串（1024 进制）。"""
    if n is None:
        return "-"
    n = float(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return "%s%d B" % (sign, int(n))
            return "%s%.1f %s" % (sign, n, unit)
        n /= 1024.0
    return "%s%.1f TB" % (sign, n)


def human_delta(n):
    if n == 0:
        return "0 B"
    s = human(n)
    return ("+" + s) if n > 0 else s


def pct(part, total):
    if not total:
        return "0.0%"
    return "%.1f%%" % (part * 100.0 / total)


def safe_name(path):
    """清理不可打印字符，避免终端/报告注入；不做路径解析也不落盘。"""
    cleaned = "".join(ch if (ord(ch) >= 32 and ch != "\x7f") else "?" for ch in str(path))
    return cleaned[:300]


def classify_ios(rel, exec_name):
    """rel 为去掉 <App>.app/ 前缀后的相对路径。返回 (category, group)。"""
    rel = rel.lstrip("/")
    base = rel.rsplit("/", 1)[-1]
    lower = base.lower()
    ext = os.path.splitext(lower)[1]
    parts = [p for p in rel.split("/") if p]

    if exec_name and rel == exec_name:
        return "main_binary", "main"
    # 调试符号优先级高于 Frameworks：框架 Modules 里的 .swiftmodule 发布包可裁剪
    if ext in DEBUG_EXTS or any(p.endswith(".dSYM") for p in parts):
        return "debug_symbols", os.path.dirname(rel) or "."
    if parts and parts[0] == "Frameworks":
        rest = "/".join(parts[1:])
        if lower == "assets.car" or lower.endswith(".car"):
            return "asset_catalog", "Assets.car"
        if lower.startswith("libswift") and lower.endswith(".dylib"):
            return "swift_runtime", base
        if len(parts) > 1 and parts[1].endswith(".framework"):
            return "frameworks", parts[1]
        if len(parts) > 1 and parts[1].endswith(".dylib"):
            return "frameworks", parts[1]
        return "frameworks", parts[1] if len(parts) > 1 else "Frameworks"
    if parts and parts[0] == "PlugIns":
        return "extensions", parts[1] if len(parts) > 1 else "PlugIns"

    # 任何位置的 .lproj 目录归入本地化
    for p in parts[:-1]:
        if p.endswith(".lproj"):
            return "localization", p[:-6]

    if lower == "assets.car" or lower.endswith(".car"):
        return "asset_catalog", "Assets.car"
    if ext in IMAGE_EXTS:
        return "images", os.path.dirname(rel) or "."
    if ext in FONT_EXTS:
        return "fonts", base
    if ext in MEDIA_EXTS:
        return "media", base
    if ext in UI_EXTS:
        return "ui_resources", os.path.dirname(rel) or "."
    if rel in ("Info.plist", "PkgInfo", "embedded.mobileprovision") or parts[0] == "_CodeSignature":
        return "metadata", "metadata"
    return "other", parts[0] if parts else "."


def classify_android(name):
    lower = name.lower()
    base = name.rsplit("/", 1)[-1]
    ext = os.path.splitext(lower)[1]
    if re.match(r"^classes\d*\.dex$", name):
        return "dex", "dex"
    if name.startswith("lib/") and ext == ".so":
        parts = name.split("/")
        abi = parts[1] if len(parts) > 2 else "lib"
        return "native_libs", abi
    if name.startswith("res/"):
        return "resources", "res"
    if name.startswith("assets/"):
        return "assets", "assets"
    if name == "resources.arsc":
        return "resources_arsc", "resources.arsc"
    if name == "AndroidManifest.xml" or name.startswith("META-INF/") or name == "stamp-cert-sha256":
        return "metadata", "metadata"
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".9.png"):
        return "resources", "res"
    return "other", base


class Package:
    """统一表示一个包：entries 为列表 [{path,size,compressed,category,group,crc,fullpath}]"""

    def __init__(self, input_path, platform, labels, app_name, entries, total_compressed=None, notes=None):
        self.input_path = input_path
        self.platform = platform
        self.labels = labels
        self.app_name = app_name
        self.entries = entries
        self.total_compressed = total_compressed
        self.notes = notes or []
        self.total_size = sum(e["size"] for e in entries)


def _read_zip_plist(zf, name):
    """读取 zip 内 Info.plist；限制解压后的体积，避免恶意压缩包造成内存暴涨。"""
    try:
        zi = zf.getinfo(name)
        if zi.file_size > MAX_PLIST_BYTES:
            return None
        data = zf.read(zi)
        if len(data) > MAX_PLIST_BYTES:
            return None
        return plistlib.loads(data)
    except Exception:
        return None


def load_zip(path):
    if not zipfile.is_zipfile(path):
        raise AuditError("不是有效的 zip/ipa/apk 文件：%s" % path)
    try:
        zf = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise AuditError("无法打开压缩包：%s（%s）" % (path, exc))
    with zf:
        infos = zf.infolist()
        names = [i.filename.replace("\\", "/") for i in infos]

        # 判定平台
        ios_match = None
        for n in names:
            m = re.match(r"^(?:.*?/)?Payload/([^/]+\.app)/", n)
            if m:
                ios_match = m.group(1)
                break
        if ios_match is None:
            for n in names:
                m = re.match(r"^([^/]+\.app)/", n)
                if m:
                    ios_match = m.group(1)
                    break
        is_android = any(n == "AndroidManifest.xml" for n in names) or any(
            re.match(r"^classes\d*\.dex$", n) for n in names
        )

        labels = IOS_LABELS
        notes = []
        exec_name = None
        entries = []
        if ios_match:
            platform = "ios"
            prefix = "Payload/%s/" % ios_match
            if not any(n.startswith(prefix) for n in names):
                prefix = "%s/" % ios_match
            app_display = ios_match
            plist = _read_zip_plist(zf, prefix + "Info.plist")
            if isinstance(plist, dict):
                exec_name = plist.get("CFBundleExecutable")
                bundle_id = plist.get("CFBundleIdentifier")
                if bundle_id:
                    notes.append("Bundle ID：%s" % safe_name(bundle_id))
            # 统计
            root_candidates = []
            for zi, n in zip(infos, names):
                if n.endswith("/"):
                    continue
                if (zi.external_attr >> 16) & 0o170000 == 0o120000:  # 跳过符号链接
                    continue
                if n.startswith("__MACOSX/") or "/__MACOSX/" in n:
                    continue
                if n.startswith(prefix):
                    rel = n[len(prefix):]
                    if not rel:
                        continue
                    cat, group = classify_ios(rel, exec_name)
                    display = "%s/%s" % (app_display, rel)
                    root_candidates.append((rel, zi, display))
                else:
                    # Payload 之外的内容（如 SwiftSupport / Symbols）
                    rel = n
                    cat, group = "payload_extra", n.split("/", 1)[0]
                    display = n
                    root_candidates.append((None, zi, display))
            for rel, zi, display in root_candidates:
                size = max(0, int(zi.file_size))
                comp = max(0, int(zi.compress_size))
                if rel is not None:
                    cat, group = classify_ios(rel, exec_name)
                else:
                    cat, group = "payload_extra", display.split("/", 1)[0]
                entries.append(
                    {
                        "path": safe_name(display),
                        "size": size,
                        "compressed": comp,
                        "category": cat,
                        "group": safe_name(group),
                        "crc": zi.CRC,
                        "is_dir": False,
                    }
                )
            # 没有 Info.plist 或 Executable 时，回退到 app 根目录最大文件作为主二进制
            if not exec_name:
                root_files = [
                    e for e in entries
                    if e["path"].startswith(app_display + "/")
                    and "/" not in e["path"][len(app_display) + 1:]
                ]
                if root_files:
                    biggest = max(root_files, key=lambda e: e["size"])
                    biggest["category"] = "main_binary"
                    biggest["group"] = "main"
                    exec_name = biggest["path"][len(app_display) + 1:]
                    notes.append("未读取到 Info.plist 的 CFBundleExecutable，按根目录最大文件推断主二进制：%s" % exec_name)
        elif is_android:
            platform = "android"
            labels = ANDROID_LABELS
            app_display = os.path.basename(path)
            exec_name = None
            for zi, n in zip(infos, names):
                if n.endswith("/"):
                    continue
                if (zi.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                if n.startswith("__MACOSX/") or "/__MACOSX/" in n:
                    continue
                cat, group = classify_android(n)
                entries.append(
                    {
                        "path": safe_name(n),
                        "size": max(0, int(zi.file_size)),
                        "compressed": max(0, int(zi.compress_size)),
                        "category": cat,
                        "group": safe_name(group),
                        "crc": zi.CRC,
                        "is_dir": False,
                    }
                )
        else:
            platform = "zip"
            labels = IOS_LABELS
            app_display = os.path.basename(path)
            for zi, n in zip(infos, names):
                if n.endswith("/"):
                    continue
                if (zi.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                if n.startswith("__MACOSX/") or "/__MACOSX/" in n:
                    continue
                cat, group = classify_ios(n, None)
                entries.append(
                    {
                        "path": safe_name(n),
                        "size": max(0, int(zi.file_size)),
                        "compressed": max(0, int(zi.compress_size)),
                        "category": cat,
                        "group": safe_name(group),
                        "crc": zi.CRC,
                        "is_dir": False,
                    }
                )
        total_compressed = sum(max(0, int(i.compress_size)) for i in infos if not i.filename.endswith("/"))
        return Package(path, platform, labels, app_display, entries, total_compressed, notes)


def _load_dir_entries(root, app_prefix, exec_name, platform, labels):
    entries = []
    root_abs = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root_abs, followlinks=False):
        # 跳过隐藏目录与常见无关目录
        dirnames[:] = [d for d in dirnames if d not in (".git", "__MACOSX") and not os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            if os.path.islink(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel_os = os.path.relpath(full, root_abs)
            rel = rel_os.replace(os.sep, "/")
            if platform == "android":
                cat, group = classify_android(rel)
            else:
                cat, group = classify_ios(rel, exec_name)
            entries.append(
                {
                    "path": safe_name("%s/%s" % (app_prefix, rel)),
                    "size": st.st_size,
                    "compressed": None,
                    "category": cat,
                    "group": safe_name(group),
                    "crc": None,
                    "fullpath": full,
                    "is_dir": False,
                    "_rel": rel,
                }
            )
    return entries


def load_dir(path):
    path = os.path.abspath(path)
    target = path
    notes = []
    platform = "directory"
    labels = IOS_LABELS
    # .xcarchive → 找 Products/Applications/*.app
    if path.rstrip("/").endswith(".xcarchive"):
        apps_dir = os.path.join(path, "Products", "Applications")
        if os.path.isdir(apps_dir):
            apps = [d for d in os.listdir(apps_dir) if d.endswith(".app") and os.path.isdir(os.path.join(apps_dir, d))]
            if apps:
                apps.sort()
                if len(apps) > 1:
                    notes.append("xcarchive 中发现多个 .app，分析第一个：%s" % apps[0])
                target = os.path.join(apps_dir, apps[0])

    if target.rstrip("/").endswith(".app"):
        platform = "ios"
        labels = IOS_LABELS
        app_display = os.path.basename(target.rstrip("/"))
        root = target
        exec_name = None
        plist_path = os.path.join(root, "Info.plist")
        if os.path.isfile(plist_path):
            try:
                with open(plist_path, "rb") as fh:
                    plist = plistlib.load(fh)
                if isinstance(plist, dict):
                    exec_name = plist.get("CFBundleExecutable")
                    if plist.get("CFBundleIdentifier"):
                        notes.append("Bundle ID：%s" % safe_name(plist.get("CFBundleIdentifier")))
            except Exception:
                pass
        entries = _load_dir_entries(root, app_display, exec_name, "ios", labels)
        if not exec_name:
            root_files = [e for e in entries if "/" not in e["_rel"]]
            if root_files:
                biggest = max(root_files, key=lambda e: e["size"])
                biggest["category"] = "main_binary"
                biggest["group"] = "main"
                notes.append("未读取到 Info.plist 的 CFBundleExecutable，按根目录最大文件推断主二进制：%s" % biggest["_rel"])
    else:
        # 普通目录：若里层有单个 .app / Payload 则递归；否则按通用分类
        app_display = os.path.basename(path.rstrip("/")) or "bundle"
        # 判断是否有 Payload/<x>.app 结构
        payload = os.path.join(path, "Payload")
        if os.path.isdir(payload):
            apps = [d for d in os.listdir(payload) if d.endswith(".app") and os.path.isdir(os.path.join(payload, d))]
            if len(apps) == 1:
                return load_dir(os.path.join(payload, apps[0]))
        if path.endswith(".apk") or os.path.isfile(os.path.join(path, "AndroidManifest.xml")):
            platform = "android"
            labels = ANDROID_LABELS
        entries = _load_dir_entries(path, app_display, None, platform, labels)

    for e in entries:
        e.pop("_rel", None)
    total_compressed = None
    return Package(path, platform, labels, app_display, entries, total_compressed, notes)


def load_package(path):
    if not os.path.exists(path):
        raise AuditError("找不到路径：%s" % path)
    if os.path.isdir(path):
        return load_dir(path)
    if zipfile.is_zipfile(path):
        return load_zip(path)
    raise AuditError(
        "不支持的文件类型：%s（支持 .ipa / .apk / .app / .xcarchive / 目录）" % path
    )


def find_duplicates(entries, platform):
    """重复文件检测：zip 用 (size, crc) 分组；目录用 size 分组后 sha256 确认。"""
    candidates = defaultdict(list)
    for e in entries:
        if e["size"] < MIN_DUP_SIZE:
            continue
        key = (e["size"], e.get("crc"))
        candidates[key].append(e)
    groups = []
    for key, items in candidates.items():
        if len(items) < 2:
            continue
        if key[1] is not None:
            groups.append(items)
        else:
            # 目录模式：计算 sha256 确认
            by_hash = defaultdict(list)
            for e in items:
                fp = e.get("fullpath")
                if not fp:
                    continue
                try:
                    h = hashlib.sha256()
                    with open(fp, "rb") as fh:
                        while True:
                            chunk = fh.read(1024 * 1024)
                            if not chunk:
                                break
                            h.update(chunk)
                    by_hash[h.hexdigest()].append(e)
                except OSError:
                    continue
            for same in by_hash.values():
                if len(same) >= 2:
                    groups.append(same)
    dup_groups = []
    for items in groups:
        size = items[0]["size"]
        items_sorted = sorted(items, key=lambda x: x["path"])
        dup_groups.append(
            {
                "size": size,
                "count": len(items_sorted),
                "wasted": size * (len(items_sorted) - 1),
                "items": [i["path"] for i in items_sorted[:6]],
                "category": items_sorted[0]["category"],
            }
        )
    dup_groups.sort(key=lambda g: -g["wasted"])
    return dup_groups


def public_entry(e):
    return {"path": e["path"], "size": e["size"], "category": e["category"], "group": e["group"]}


def analyze_package(path, top=10, budget_mb=None):
    pkg = load_package(path)
    entries = pkg.entries
    total = pkg.total_size
    labels = pkg.labels

    cat_size = defaultdict(int)
    cat_count = defaultdict(int)
    for e in entries:
        cat_size[e["category"]] += e["size"]
        cat_count[e["category"]] += 1
    categories = []
    for cat, size in sorted(cat_size.items(), key=lambda kv: (-kv[1], kv[0])):
        categories.append(
            {
                "id": cat,
                "label": labels.get(cat, cat),
                "size": size,
                "count": cat_count[cat],
                "percent": round(size * 100.0 / total, 2) if total else 0.0,
            }
        )

    top_files = [public_entry(e) for e in sorted(entries, key=lambda x: (-x["size"], x["path"]))[:top]]

    # 分组聚合（框架 / ABI / 本地化）
    groups = defaultdict(lambda: {"size": 0, "count": 0, "category": ""})
    for e in entries:
        if e["category"] in ("frameworks", "swift_runtime", "extensions", "native_libs", "localization"):
            g = groups[(e["category"], e["group"])]
            g["size"] += e["size"]
            g["count"] += 1
            g["category"] = e["category"]
    group_stats = []
    for (cat, name), g in groups.items():
        group_stats.append(
            {
                "category": cat,
                "name": name,
                "size": g["size"],
                "count": g["count"],
                "percent": round(g["size"] * 100.0 / total, 2) if total else 0.0,
            }
        )
    frameworks = sorted(
        [g for g in group_stats if g["category"] in ("frameworks", "swift_runtime", "extensions")],
        key=lambda g: -g["size"],
    )[:top]
    abis = sorted([g for g in group_stats if g["category"] == "native_libs"], key=lambda g: -g["size"])
    localizations = sorted([g for g in group_stats if g["category"] == "localization"], key=lambda g: -g["size"])[:top]

    debug_entries = sorted([e for e in entries if e["category"] == "debug_symbols"], key=lambda x: -x["size"])
    debug_symbols = {
        "size": sum(e["size"] for e in debug_entries),
        "count": len(debug_entries),
        "items": [public_entry(e) for e in debug_entries[:top]],
    }
    large_images = sorted(
        [e for e in entries if e["category"] == "images" and e["size"] >= LARGE_IMAGE_BYTES],
        key=lambda x: -x["size"],
    )
    images_summary = {
        "total_size": sum(e["size"] for e in entries if e["category"] == "images"),
        "large_count": len(large_images),
        "large_size": sum(e["size"] for e in large_images),
        "items": [public_entry(e) for e in large_images[:top]],
    }

    duplicates = find_duplicates(entries, pkg.platform)
    dup_wasted = sum(g["wasted"] for g in duplicates)
    dup_total_files = sum(g["count"] - 1 for g in duplicates)

    warnings = []
    if debug_symbols["size"] > 0:
        warnings.append(
            {
                "level": "warn",
                "title": "发现调试符号文件",
                "detail": "%d 个调试符号文件（%s），发布包不应包含，可在打包阶段剥离 / 关闭 `DEBUG_INFORMATION_FORMAT` 或清理 Modules 目录。"
                % (debug_symbols["count"], human(debug_symbols["size"])),
            }
        )
    if dup_wasted > 0:
        warnings.append(
            {
                "level": "warn",
                "title": "存在内容完全相同的文件",
                "detail": "%d 组重复文件，多占 %s（约 %s）。"
                % (len(duplicates), human(dup_wasted), pct(dup_wasted, total)),
            }
        )
    if images_summary["large_count"] > 0:
        warnings.append(
            {
                "level": "info",
                "title": "存在较大的图片资源",
                "detail": "%d 张图片大于 200KB，共 %s；可转为 HEIC/WebP、适当降分辨率或放入 Asset Catalog 使用压缩。"
                % (images_summary["large_count"], human(images_summary["large_size"])),
            }
        )
    if pkg.platform == "ios" and localizations:
        top_loc = localizations[0]
        loc_total = sum(g["size"] for g in localizations)
        if loc_total >= 16 * 1024 and loc_total >= total * 0.02:
            warnings.append(
                {
                    "level": "info",
                    "title": "本地化资源占比",
                    "detail": "共 %s（%s），最大语言 %s（%s）。多语言不是都要随包下发时，可评估 On-Demand Resources / 按语言裁剪。"
                    % (human(loc_total), pct(loc_total, total), top_loc["name"], human(top_loc["size"])),
                }
            )
    if pkg.platform == "android" and len(abis) > 1:
        abi_names = "、".join(g["name"] for g in abis)
        warnings.append(
            {
                "level": "warn",
                "title": "包含多个 ABI 的原生库",
                "detail": "共 %d 个 ABI：%s。优先发布 AAB（App Bundle）按设备下发；或评估 `abiFilters` 只保留 arm64-v8a，可为国内渠道包明显瘦身。"
                % (len(abis), abi_names),
            }
        )
    if pkg.notes:
        for n in pkg.notes:
            warnings.append({"level": "info", "title": "说明", "detail": n})

    budget = None
    if budget_mb is not None:
        limit = int(budget_mb * 1024 * 1024)
        over = total - limit
        budget = {
            "budget_mb": budget_mb,
            "budget_bytes": limit,
            "used_bytes": total,
            "over_bytes": max(0, over),
            "remaining_bytes": max(0, -over),
            "exceeded": over > 0,
            "percent_used": round(total * 100.0 / limit, 1) if limit else 0.0,
            "basis": "解压后体积（近似安装体积）",
        }
        if over > 0:
            warnings.insert(
                0,
                {
                    "level": "error",
                    "title": "超出体积预算",
                    "detail": "当前 %s，超出预算 %s MB 共 %s（已用 %s%%）。"
                    % (human(total), budget_mb, human(over), budget["percent_used"]),
                },
            )
        else:
            warnings.insert(
                0,
                {
                    "level": "info",
                    "title": "体积在预算内",
                    "detail": "当前 %s / 预算 %s MB，已用 %s%%，剩余 %s。"
                    % (human(total), budget_mb, budget["percent_used"], human(-over)),
                },
            )

    result = {
        "version": VERSION,
        "input": path,
        "platform": pkg.platform,
        "app_name": pkg.app_name,
        "total_size": total,
        "total_compressed": pkg.total_compressed,
        "file_count": len(entries),
        "categories": categories,
        "top_files": top_files,
        "frameworks": frameworks,
        "abis": abis,
        "localizations": localizations,
        "debug_symbols": debug_symbols,
        "images": images_summary,
        "duplicates": {
            "total_wasted": dup_wasted,
            "groups": duplicates[:top],
            "redundant_files": dup_total_files,
        },
        "warnings": warnings,
        "budget": budget,
        "labels": dict(labels),
    }
    # 内部字段供 compare 使用，写 JSON / Markdown 前剔除
    result["_entry_map"] = {e["path"]: e for e in entries}
    return result


# ---------------- Markdown 渲染 ----------------

def _md_escape(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def _bar(percent, width=10):
    filled = int(round(max(0.0, min(100.0, percent)) / 100.0 * width))
    if percent > 0 and filled == 0:
        filled = 1
    return "█" * filled + "░" * (width - filled)


def render_report(result, top=10):
    r = result
    total = r["total_size"]
    labels = r["labels"]
    platform_name = {"ios": "iOS（IPA / App）", "android": "Android（APK）", "zip": "ZIP 包", "directory": "目录"}.get(r["platform"], r["platform"])
    out = []
    out.append("# App 包体积体检报告")
    out.append("")
    out.append("- 输入：`%s`" % safe_name(r["input"]))
    out.append("- 平台 / 应用：%s ｜ `%s`" % (platform_name, safe_name(r["app_name"])))
    out.append(
        "- 解压后总体积：**%s**（%d 个文件）%s"
        % (
            human(total),
            r["file_count"],
            (" ｜ 压缩包体积：%s" % human(r["total_compressed"])) if r.get("total_compressed") is not None else "",
        )
    )
    if r.get("budget"):
        b = r["budget"]
        status = "❌ 超出预算" if b["exceeded"] else "✅ 预算内"
        out.append("- 体积预算：%s MB（基准：%s）→ %s" % (b["budget_mb"], b["basis"], status))
    out.append("")

    # 结论与提示
    out.append("## 体检结论")
    out.append("")
    if r["warnings"]:
        for w in r["warnings"]:
            icon = {"error": "❌", "warn": "⚠️", "info": "ℹ️"}.get(w["level"], "•")
            out.append("- %s **%s**：%s" % (icon, w["title"], w["detail"]))
    else:
        out.append("- 未发现明显可优化项。")
    out.append("")

    # 分类构成
    out.append("## 体积构成")
    out.append("")
    out.append("| 分类 | 体积 | 占比 | 文件数 | 分布 |")
    out.append("|------|------|------|--------|------|")
    for c in r["categories"]:
        out.append(
            "| %s | %s | %s | %d | `%s` |"
            % (c["label"], human(c["size"]), pct(c["size"], total), c["count"], _bar(c["percent"]))
        )
    out.append("")

    # Top 文件
    out.append("## Top %d 最大文件" % top)
    out.append("")
    out.append("| # | 文件 | 体积 | 占比 | 分类 |")
    out.append("|---|------|------|------|------|")
    for i, f in enumerate(r["top_files"], 1):
        out.append(
            "| %d | `%s` | %s | %s | %s |"
            % (i, _md_escape(f["path"]), human(f["size"]), pct(f["size"], total), labels.get(f["category"], f["category"]))
        )
    out.append("")

    # 框架 / ABI
    if r["platform"] == "android":
        if r["abis"]:
            out.append("## ABI 分布")
            out.append("")
            out.append("| ABI | 体积 | 占比 | .so 文件数 |")
            out.append("|-----|------|------|-----------|")
            for g in r["abis"]:
                out.append("| %s | %s | %s | %d |" % (g["name"], human(g["size"]), pct(g["size"], total), g["count"]))
            out.append("")
    else:
        if r["frameworks"]:
            out.append("## 框架 Top %d" % top)
            out.append("")
            out.append("| 框架 | 体积 | 占比 | 文件数 |")
            out.append("|------|------|------|--------|")
            for g in r["frameworks"]:
                out.append("| `%s` | %s | %s | %d |" % (_md_escape(g["name"]), human(g["size"]), pct(g["size"], total), g["count"]))
            out.append("")

    # 本地化
    if r["localizations"]:
        out.append("## 本地化资源 Top %d" % top)
        out.append("")
        out.append("| 语言目录 | 体积 | 占比 | 文件数 |")
        out.append("|----------|------|------|--------|")
        for g in r["localizations"]:
            out.append("| `%s` | %s | %s | %d |" % (_md_escape(g["name"]), human(g["size"]), pct(g["size"], total), g["count"]))
        out.append("")

    # 调试符号
    if r["debug_symbols"]["count"] > 0:
        out.append("## 调试符号残留（可裁剪，共 %s）" % human(r["debug_symbols"]["size"]))
        out.append("")
        out.append("| 文件 | 体积 |")
        out.append("|------|------|")
        for it in r["debug_symbols"]["items"]:
            out.append("| `%s` | %s |" % (_md_escape(it["path"]), human(it["size"])))
        if r["debug_symbols"]["count"] > len(r["debug_symbols"]["items"]):
            out.append("")
            out.append("其余 %d 个文件见 JSON 输出。" % (r["debug_symbols"]["count"] - len(r["debug_symbols"]["items"])))
        out.append("")

    # 大图
    if r["images"]["large_count"] > 0:
        out.append("## 较大图片（≥ 200KB，共 %d 张 / %s）" % (r["images"]["large_count"], human(r["images"]["large_size"])))
        out.append("")
        out.append("| 文件 | 体积 |")
        out.append("|------|------|")
        for it in r["images"]["items"]:
            out.append("| `%s` | %s |" % (_md_escape(it["path"]), human(it["size"])))
        out.append("")

    # 重复文件
    out.append("## 重复文件（潜在节省 %s）" % human(r["duplicates"]["total_wasted"]))
    out.append("")
    if not r["duplicates"]["groups"]:
        out.append("未发现 ≥1KB 的重复文件。")
        out.append("")
    else:
        for i, g in enumerate(r["duplicates"]["groups"], 1):
            out.append(
                "### %d. %d 份相同文件，每份 %s，浪费 %s"
                % (i, g["count"], human(g["size"]), human(g["wasted"]))
            )
            out.append("")
            for p in g["items"]:
                out.append("- `%s`" % _md_escape(p))
            if g["count"] > len(g["items"]):
                out.append("- …其余 %d 份" % (g["count"] - len(g["items"])))
            out.append("")
        if r["duplicates"]["redundant_files"] > 0:
            out.append("合计 %d 个冗余文件，节省估算按未压缩体积计算。" % r["duplicates"]["redundant_files"])
            out.append("")

    # 建议
    out.append("## 优化建议")
    out.append("")
    tips = []
    if r["debug_symbols"]["size"] > 0:
        tips.append("移除调试符号（`.swiftmodule` / `.dSYM` 等）：发布包只需保留符号表在 dSYM 中归档，不需要放入 App。")
    if r["duplicates"]["total_wasted"] > 0:
        tips.append("合并重复文件：优先处理同一资源的多个拷贝（如重复打包的图片、配置文件、SDK 资源）。")
    if r["images"]["large_count"] > 0:
        tips.append("压缩大图：使用 Asset Catalog 的 HEIC/压缩选项，去掉未使用的 @2x/@3x，或改用矢量 PDF。")
    if r["platform"] == "android" and len(r["abis"]) > 1:
        tips.append("减少 ABI 数量：发布 App Bundle 或 `abiFilters` 只保留 arm64-v8a（确认无 32 位设备要求）。")
    big_fw = [g for g in r["frameworks"] if g["percent"] >= 15]
    if big_fw:
        tips.append("关注大框架：%s 占比超过 15%%，评估静态链接、裁剪未使用架构、去掉调试符号。" % "、".join("`%s`" % g["name"] for g in big_fw[:3]))
    if r.get("budget") and r["budget"]["exceeded"]:
        tips.append("体积已超预算：先用 `--compare` 对比上一版本，定位增量最大的文件/分类。")
    if not tips:
        tips.append("当前包结构健康；建议每次发版前运行一次并与上一版本 `--compare`，为体积增长设门槛。")
    for i, t in enumerate(tips, 1):
        out.append("%d. %s" % (i, t))
    out.append("")
    return "\n".join(out)


def render_compare(new_res, old_res, top=10):
    r_new, r_old = new_res, old_res
    total_new = r_new["total_size"]
    total_old = r_old["total_size"]
    delta = total_new - total_old
    pct_delta = (delta * 100.0 / total_old) if total_old else 0.0
    labels = r_new["labels"]
    out = []
    out.append("# App 包体积对比报告")
    out.append("")
    out.append("- 新版本：`%s`（%s）" % (safe_name(r_new["input"]), human(total_new)))
    out.append("- 旧版本：`%s`（%s）" % (safe_name(r_old["input"]), human(total_old)))
    out.append("- 体积变化：**%s**（%+.1f%%）" % (human_delta(delta), pct_delta))
    out.append("- 文件数变化：%d → %d（%+d）" % (r_old["file_count"], r_new["file_count"], r_new["file_count"] - r_old["file_count"]))
    if r_new.get("budget"):
        b = r_new["budget"]
        out.append(
            "- 体积预算：%s MB → %s（当前 %s，已用 %s%%）"
            % (b["budget_mb"], "❌ 超出" if b["exceeded"] else "✅ 预算内", human(total_new), b["percent_used"])
        )
    out.append("")

    # 结论
    out.append("## 结论（先看这里）")
    out.append("")
    cat_delta = defaultdict(int)
    for c in r_new["categories"]:
        cat_delta[c["id"]] += c["size"]
    for c in r_old["categories"]:
        cat_delta[c["id"]] -= c["size"]
    grown_cats = sorted([(k, v) for k, v in cat_delta.items() if v > 0], key=lambda kv: -kv[1])
    shrunk_cats = sorted([(k, v) for k, v in cat_delta.items() if v < 0], key=lambda kv: kv[1])
    if delta > 0:
        out.append("- 新版本增大了 **%s**。" % human(delta))
        if grown_cats:
            out.append("- 增量最大的分类：%s。" % "、".join("%s +%s" % (labels.get(k, k), human(v)) for k, v in grown_cats[:3]))
    elif delta < 0:
        out.append("- 新版本减小了 **%s**。" % human(-delta))
        if shrunk_cats:
            out.append("- 缩减最大的分类：%s。" % "、".join("%s %s" % (labels.get(k, k), human(v)) for k, v in shrunk_cats[:3]))
    else:
        out.append("- 两个版本总体积相同。")
    if r_new.get("budget") and r_new["budget"]["exceeded"]:
        out.append("- ❌ 已超出体积预算 %s，必须瘦身或确认预算。" % human(r_new["budget"]["over_bytes"]))
    out.append("")

    # 分类对比
    out.append("## 分类体积变化")
    out.append("")
    out.append("| 分类 | 旧版本 | 新版本 | 变化 | 占比变化 |")
    out.append("|------|--------|--------|------|----------|")
    all_cats = []
    for c in r_new["categories"]:
        all_cats.append(c["id"])
    for c in r_old["categories"]:
        if c["id"] not in all_cats:
            all_cats.append(c["id"])
    size_new = {c["id"]: c["size"] for c in r_new["categories"]}
    size_old = {c["id"]: c["size"] for c in r_old["categories"]}
    for cid in sorted(all_cats, key=lambda k: -abs(cat_delta[k])):
        d = cat_delta[cid]
        po = (size_old.get(cid, 0) * 100.0 / total_old) if total_old else 0.0
        pn = (size_new.get(cid, 0) * 100.0 / total_new) if total_new else 0.0
        out.append(
            "| %s | %s | %s | %s | %+.1f pp |"
            % (labels.get(cid, cid), human(size_old.get(cid, 0)), human(size_new.get(cid, 0)), human_delta(d), pn - po)
        )
    out.append("")

    # 文件差异
    old_map = r_old.get("_entry_map", {})
    new_map = r_new.get("_entry_map", {})
    old_paths = set(old_map)
    new_paths = set(new_map)
    added = sorted([p for p in new_paths - old_paths if new_map[p]["size"] > 0], key=lambda p: -new_map[p]["size"])[:top]
    removed = sorted([p for p in old_paths - new_paths if old_map[p]["size"] > 0], key=lambda p: -old_map[p]["size"])[:top]
    grown = []
    shrunk = []
    for p in old_paths & new_paths:
        d = new_map[p]["size"] - old_map[p]["size"]
        if d > 0:
            grown.append((p, d))
        elif d < 0:
            shrunk.append((p, d))
    grown.sort(key=lambda x: -x[1])
    shrunk.sort(key=lambda x: x[1])

    def table(title, rows, emoji_label):
        out.append("## %s" % title)
        out.append("")
        if not rows:
            out.append("无。")
            out.append("")
            return
        out.append("| 文件 | 变化 | 体积 | 分类 |")
        out.append("|------|------|------|------|")
        for p, d, base_size, cat in rows:
            out.append(
                "| `%s` | %s | %s | %s |"
                % (_md_escape(p), human_delta(d), human(base_size), labels.get(cat, cat))
            )
        out.append("")

    table("新增文件 Top %d" % top, [(p, new_map[p]["size"], new_map[p]["size"], new_map[p]["category"]) for p in added], "new")
    table("变大文件 Top %d" % top, [(p, d, new_map[p]["size"], new_map[p]["category"]) for p, d in grown[:top]], "grow")
    table("删除文件 Top %d" % top, [(p, -old_map[p]["size"], old_map[p]["size"], old_map[p]["category"]) for p in removed], "del")
    table("变小文件 Top %d" % top, [(p, d, new_map[p]["size"], new_map[p]["category"]) for p, d in shrunk[:top]], "shrink")

    # 建议
    out.append("## 建议")
    out.append("")
    tips = []
    if delta > 0:
        sources = [(p, new_map[p]["size"]) for p in added if p in new_map]
        sources += [(p, d) for p, d in grown]
        sources.sort(key=lambda x: -x[1])
        if sources:
            top3 = sources[:3]
            tips.append(
                "本次增量 Top 来源：%s。确认是否符合预期，必要时优化或延迟加载。"
                % "、".join("`%s`（+%s）" % (_md_escape(p.rsplit("/", 1)[-1]), human(d)) for p, d in top3)
            )
    if r_new.get("budget") and r_new["budget"]["exceeded"]:
        tips.append("已超预算：优先处理新增/变大的大文件与新增框架，再运行本报告确认回到预算内。")
    if not tips:
        tips.append("体积变化在预期内；建议把 `--budget-mb` + `--fail-over-budget` 接入 CI，设增长门槛。")
    for i, t in enumerate(tips, 1):
        out.append("%d. %s" % (i, t))
    out.append("")
    return "\n".join(out)


# ---------------- 公共 JSON ----------------

def strip_internal(res):
    return {k: v for k, v in res.items() if not k.startswith("_")}


def compare_summary(new_res, old_res):
    old_map = old_res.get("_entry_map", {})
    new_map = new_res.get("_entry_map", {})
    delta = new_res["total_size"] - old_res["total_size"]
    added = [p for p in set(new_map) - set(old_map)]
    removed = [p for p in set(old_map) - set(new_map)]
    grown = []
    shrunk = []
    for p in set(old_map) & set(new_map):
        d = new_map[p]["size"] - old_map[p]["size"]
        if d > 0:
            grown.append((p, d))
        elif d < 0:
            shrunk.append((p, d))
    cat_delta = defaultdict(int)
    for c in new_res["categories"]:
        cat_delta[c["id"]] += c["size"]
    for c in old_res["categories"]:
        cat_delta[c["id"]] -= c["size"]
    return {
        "old": strip_internal(old_res),
        "new": strip_internal(new_res),
        "delta": {
            "total_size": delta,
            "percent": round((delta * 100.0 / old_res["total_size"]) if old_res["total_size"] else 0.0, 2),
            "added_count": len(added),
            "removed_count": len(removed),
            "category_delta": dict(sorted(cat_delta.items(), key=lambda kv: -abs(kv[1]))),
        },
    }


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
    parser = argparse.ArgumentParser(description="App 包体积体检（支持 IPA / APK / App / xcarchive / 目录，本地运行不联网）")
    parser.add_argument("input", help="要分析的包或目录路径")
    parser.add_argument("--compare", default=None, help="旧版本路径；与 input（新版本）对比")
    parser.add_argument("--out", default="-", help="Markdown 报告输出路径，默认 stdout")
    parser.add_argument("--json-out", default=None, help="可选：结构化 JSON 输出路径")
    parser.add_argument("--top", type=int, default=10, help="各列表展示条数，默认 10，范围 1-50")
    parser.add_argument("--budget-mb", type=float, default=None, help="体积预算（MB，按解压后体积）")
    parser.add_argument("--fail-over-budget", action="store_true", help="超出预算时以退出码 2 结束（用于 CI 卡口）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    if args.top < 1 or args.top > 50:
        parser.error("--top 取值范围 1-50")
    if args.budget_mb is not None and args.budget_mb <= 0:
        parser.error("--budget-mb 必须大于 0")

    try:
        new_res = analyze_package(args.input, top=args.top, budget_mb=args.budget_mb)
        old_res = None
        if args.compare:
            old_res = analyze_package(args.compare, top=args.top)
    except AuditError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 1
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        sys.stderr.write("错误：读取失败：%s\n" % exc)
        return 1

    if old_res is not None:
        md = render_compare(new_res, old_res, top=args.top)
        json_obj = {"version": VERSION, **compare_summary(new_res, old_res)}
    else:
        md = render_report(new_res, top=args.top)
        json_obj = {"version": VERSION, **strip_internal(new_res)}

    write_text(args.out, md, args.force)
    if args.json_out:
        write_text(args.json_out, json.dumps(json_obj, ensure_ascii=False, indent=2) + "\n", args.force)

    if args.fail_over_budget and new_res.get("budget") and new_res["budget"]["exceeded"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
