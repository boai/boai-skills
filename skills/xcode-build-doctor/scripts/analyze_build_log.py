#!/usr/bin/env python3
"""
Xcode 构建日志诊断（xcodebuild-build-doctor）
------------------------------------------------
把 xcodebuild 的原始构建日志解析成结构化诊断报告：
  - 区分「根因错误」和「级联失败现象」
  - 去重（同一错误在多架构 / 多 target 重复出现时合并计数）
  - 按类别给出修复建议
  - 输出 Markdown 报告 + 可选 JSON

设计约束：
  - 纯 Python 标准库，单遍流式读取，不联网
  - 不执行日志里的任何内容
  - 对 Bearer Token / token=xxx 等敏感串做脱敏后再写入报告
  - 内存有上限：去重错误最多保留 5000 条、警告 10000 条，超出只计数

用法：
  python3 analyze_build_log.py --input build.log
  python3 analyze_build_log.py --input build.log --out report.md --json-out report.json
  xcodebuild ... 2>&1 | python3 analyze_build_log.py --input -
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from functools import lru_cache

VERSION = "1.0.0"
MAX_EVIDENCE = 300
MAX_ERROR_ENTRIES = 5000
MAX_WARNING_ENTRIES = 10000
MAX_UNDEFINED_SYMBOLS = 30
MAX_FAILED_COMMANDS = 40
MAX_OCCURRENCES_STORED = 5

# 分类元数据：label 用于报告展示，advice 是默认修复建议
CATEGORIES = OrderedDict(
    [
        (
            "compile_error",
            {
                "label": "编译错误",
                "advice": "定位到首个报错的文件:行号，先从最早出现的错误改起；后续报错常为级联现象。"
                "改完清理 DerivedData 或执行 `xcodebuild clean build` 后重试。",
            },
        ),
        (
            "missing_module",
            {
                "label": "缺少模块",
                "advice": "检查 `import` 名称拼写；确认该文件所在 target 已声明对应依赖（Build Phases → Link Binary / SPM target dependencies）；"
                "检查 Framework Search Paths 与是否已执行依赖解析。",
            },
        ),
        (
            "linker_undefined_symbol",
            {
                "label": "链接：未定义符号",
                "advice": "根据符号名定位所属源文件或库：确认源文件已加入当前 target、依赖 framework/库已链接；"
                "Objective-C 类符号常需在 Other Linker Flags 加 `-ObjC`；C/C++ 符号检查 `extern \"C\"` 与 .m/.mm 后缀。",
            },
        ),
        (
            "linker_framework",
            {
                "label": "链接：找不到 Framework / 库",
                "advice": "确认 framework 已加入 Link Binary With Libraries 且 Embed & Sign 正确；检查 Framework Search Paths / Library Search Paths；"
                "确认路径下确实存在对应 .framework 或 .a/.dylib（注意大小写）。",
            },
        ),
        (
            "linker_duplicate_symbol",
            {
                "label": "链接：符号重复",
                "advice": "检查同一源文件是否被重复加入多个 target / 静态库，或同一第三方库被重复链接；"
                "按日志中列出的两个目标文件反查来源，移除其中一份。",
            },
        ),
        (
            "signing",
            {
                "label": "签名与证书",
                "advice": "在 Xcode 的 Signing & Capabilities 中选择正确的 Team；确认 Bundle ID 有对应的 Provisioning Profile 且证书已安装在本机；"
                "CI 环境检查 `DEVELOPMENT_TEAM`、`PROVISIONING_PROFILE_SPECIFIER`、`CODE_SIGN_IDENTITY` 参数以及 keychain 解锁状态。",
            },
        ),
        (
            "dependency",
            {
                "label": "依赖解析（SPM / CocoaPods）",
                "advice": "先执行 `xcodebuild -resolvePackageDependencies` 看具体是哪个包失败；"
                "Xcode 里可用 File → Packages → Reset Package Caches；检查网络/代理/镜像、tag 或分支是否仍存在、Package.resolved 是否有冲突。",
            },
        ),
        (
            "destination",
            {
                "label": "运行目标 / 模拟器",
                "advice": "执行 `xcrun simctl list devices available` 查看真实可用的设备名与运行时；"
                "修正 `-destination` 参数（设备名、OS 版本、platform），确认对应 iOS Simulator runtime 已安装。",
            },
        ),
        (
            "architecture",
            {
                "label": "架构不匹配",
                "advice": "检查第三方依赖是否提供完整的 XCFramework（含模拟器 arm64 slice）；不要盲目在 EXCLUDED_ARCHS 里排除 arm64；"
                "旧版 fat framework 需更新或改用 XCFramework。",
            },
        ),
        (
            "resource_asset",
            {
                "label": "资源 / 资产目录 / 界面文件",
                "advice": "查看 actool / ibtool 给出的具体资源名：常见原因是 Contents.json 损坏、图片文件名大小写不匹配、同名资源冲突或文件缺失；"
                "用 `xcrun actool` 单独编译 Assets.xcassets 可看到完整报错。",
            },
        ),
        (
            "duplicate_output",
            {
                "label": "重复产物",
                "advice": "同一文件被多个 target 或 Build Phase 重复产出/拷贝。检查 Copy Bundle Resources、Embed Frameworks、"
                "\"Multiple commands produce\" 列出的路径，移除重复项。",
            },
        ),
        (
            "missing_input",
            {
                "label": "输入文件缺失",
                "advice": "Build Phase 或 Compile Sources 引用了不存在的文件。检查文件是否被移动/删除、文件名大小写、"
                "git 子模块/大文件是否拉取完整，然后重新生成工程引用。",
            },
        ),
        (
            "build_phase",
            {
                "label": "构建脚本阶段",
                "advice": "查看 Run Script 的完整输出（通常是脚本依赖的工具未安装、路径含空格、脚本退出码非 0，或 SwiftLint/生成代码脚本拦截）；"
                "在本机终端单独执行该脚本定位。",
            },
        ),
        (
            "compiler_crash",
            {
                "label": "编译器崩溃",
                "advice": "记录触发崩溃的源文件（常为超大表达式、复杂类型推断或宏展开）；尝试关闭增量编译、清理 DerivedData，"
                "拆分复杂表达式/显式标注类型；仍复现则查对应 Xcode / Swift 版本的已知问题。",
            },
        ),
        (
            "environment",
            {
                "label": "构建环境",
                "advice": "清理磁盘空间（DerivedData、模拟器缓存）或检查目录权限；CI 上检查工作目录可写、磁盘配额未满。",
            },
        ),
        (
            "test_failure",
            {
                "label": "测试失败",
                "advice": "查看首个失败用例的断言信息与测试输出；确认是代码回归还是用例数据/环境依赖（模拟器、网络桩、时区、本地化）。",
            },
        ),
        (
            "other_error",
            {
                "label": "其他错误",
                "advice": "按日志中最早出现的原始错误信息定位；如信息被截断，可搜索上下文或带 `-verbose` 重新构建。",
            },
        ),
    ]
)

TIMESTAMP_PREFIX = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\s+|\[\d{1,2}:\d{2}:\d{2}(?:\.\d+)?\]\s+)"
)
DIAG_RE = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:]+?):(?P<line>\d+)(?::(?P<col>\d+))?:\s"
    r"(?P<sev>error|warning|fatal error|remark|note):\s(?P<msg>.*)$"
)
GENERIC_ERROR_RE = re.compile(r"^(?:xcodebuild:\s*)?error:\s?(?P<msg>.*)$")
GENERIC_WARNING_RE = re.compile(r"^(?:(?:xcodebuild|clang|swiftc|swift):\s*)?warning:\s?(?P<msg>.*)$")
UNDEFINED_HEADER_RE = re.compile(r"^Undefined symbols for architecture\s+(\S+?):?\s*$")
UNDEFINED_SYMBOL_RE = re.compile(r'^\s+"([^"]+)"')
UNDEFINED_FOOTER_RE = re.compile(r"^(?:ld|clang|clang\+\+):\s*symbol\(s\) not found")
DUPLICATE_SYMBOL_RE = re.compile(r"^duplicate symbol\s+'([^']+)'\s+in:")
LD_FRAMEWORK_RE = re.compile(r"^ld:\s*framework not found\s+(\S+)")
LD_LIBRARY_RE = re.compile(r"^ld:\s*library not found for\s+(-l\S+|\S+)")
LD_WARNING_RE = re.compile(r"^ld:\s*warning:\s*(.*)$")
LD_OTHER_RE = re.compile(r"^ld:\s*(.*)$")
CMD_FAIL_RE = re.compile(r"^Command\s+(.+?)\s+failed with a nonzero exit code\s*$")
STATUS_RE = re.compile(r"^\*\*\s+((?:BUILD|ARCHIVE|TEST|CLEAN)\s+(?:SUCCEEDED|FAILED))\s+\*\*")
FAILED_CMDS_HEADER = "The following build commands failed:"
FAILED_CMDS_COUNT_RE = re.compile(r"^\(\d+\s+failures?\)\s*$")
TEST_FAIL_RE = re.compile(r"^Test Case '([^']+)' failed(?:\s*\(([^)]*)\))?")
WHILE_EVAL_RE = re.compile(r"^While evaluating request")

# 仅作为级联噪音、不作为根因展示的 error 摘要行
CASCADE_SUMMARY_PATTERNS = (
    "emit-module command failed",
    "compile command failed",
    "link command failed",
    "merge-module command failed",
    "swift-frontend command failed",
    "clang command failed",
    "the following build commands failed",
)

SECRET_PATTERNS = [
    (
        re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,}"),
        lambda m: m.group(1) + " ***",
    ),
    (
        re.compile(
            r"(?i)\b([A-Za-z0-9_]*(?:token|api[_-]?key|secret|password|passwd|pwd))"
            r"([\"']?\s*[=:]\s*[\"']?)([^\s&\"'<>]+)"
        ),
        lambda m: m.group(1) + m.group(2) + "***",
    ),
    (
        re.compile(r"(?i)(https?://[^/\s:@]+:)([^@\s/]+)(@)"),
        lambda m: m.group(1) + "***" + m.group(3),
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b"),
        lambda m: "eyJ***",
    ),
]


# SECRET_PATTERNS[1]（token/key/secret/password=...）匹配不到关键词时必然失败；
# 纯 ASCII 文本先用子串快速判定，命中不了就跳过这条最贵的正则（输出完全一致）。
_SECRET_KEYWORDS = ("token", "secret", "password", "passwd", "pwd", "apikey", "api_key", "api-key")


def redact(text: str) -> str:
    ascii_low = text.lower() if text.isascii() else None
    for i, (pattern, repl) in enumerate(SECRET_PATTERNS):
        if i == 1 and ascii_low is not None and not any(k in ascii_low for k in _SECRET_KEYWORDS):
            continue
        text = pattern.sub(repl, text)
    return text


def clip(text: str, limit: int = MAX_EVIDENCE) -> str:
    text = redact(" ".join(str(text).split()))
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


@lru_cache(maxsize=4096)
def normalize_pattern(msg: str) -> str:
    s = redact(msg)
    s = re.sub(r"'[^']*'", "'…'", s)
    s = re.sub(r'"[^"]*"', '"…"', s)
    s = re.sub(r"`[^`]*`", "`…`", s)
    s = re.sub(r"\b0x[0-9a-fA-F]+\b", "0x…", s)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "N", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:160]


def classify_message(msg: str, has_location: bool) -> str:
    low = msg.lower()
    if any(
        k in low
        for k in (
            "signing for",
            "no profiles for",
            "provisioning profile",
            "code sign",
            "development team",
            "entitlement",
            "signing certificate",
            "requires a profile",
        )
    ):
        return "signing"
    if any(
        k in low
        for k in (
            "could not resolve package",
            "dependencies could not be resolved",
            "resolve package",
            "package.resolved",
            "unable to resolve product",
            "failed to resolve dependencies",
            "unknown package",
        )
    ):
        return "dependency"
    if any(
        k in low
        for k in (
            "unable to find a destination",
            "destination specifier",
            "no devices are available",
            "requested device could not be found",
            "destination not found",
        )
    ):
        return "destination"
    if "no such module" in low:
        return "missing_module"
    if any(
        k in low
        for k in (
            "building for ios simulator, but linking",
            "building for ios simulator, but the linked",
            "built for ios simulator",
            "arm64-apple-ios-simulator",
            "unsupported architecture",
            "could not find module",
            "missing required module",
        )
    ):
        return "architecture"
    if any(
        k in low
        for k in (
            "actool",
            "ibtool",
            "storyboard",
            "xib",
            "assets.xcassets",
            "asset catalog",
            "com.apple.actool",
            "compileassetcatalog",
        )
    ):
        return "resource_asset"
    if "multiple commands produce" in low or "duplicate output file" in low:
        return "duplicate_output"
    if "build input file cannot be found" in low or "no such file or directory" in low:
        return "missing_input"
    if any(
        k in low
        for k in ("no space left on device", "permission denied", "read-only file system", "disk full")
    ):
        return "environment"
    if any(
        k in low
        for k in (
            "please submit a bug report",
            "segmentation fault",
            "stack dump",
            "swift frontend command failed",
            "while evaluating request",
            "compiler is unable to type-check",
        )
    ):
        return "compiler_crash"
    if any(k in low for k in ("phasescriptexecution", "run script", "script phase")):
        return "build_phase"
    if "framework not found" in low:
        return "linker_framework"
    if "library not found" in low:
        return "linker_framework"
    if "undefined symbol" in low or "undefined reference" in low:
        return "linker_undefined_symbol"
    if "duplicate symbol" in low:
        return "linker_duplicate_symbol"
    if "test" in low and "failed" in low:
        return "test_failure"
    if has_location:
        return "compile_error"
    return "other_error"


class BuildLogAnalyzer:
    def __init__(self, top: int = 5):
        self.top = max(1, top)
        self.line_count = 0
        self.errors = OrderedDict()  # key -> entry
        self.warnings = OrderedDict()
        self.warning_patterns = Counter()
        self.error_patterns = Counter()
        self.failed_commands = []
        self.failed_tests = []
        self.statuses = []
        self.first_error_seq = None
        self.seq = 0
        self.error_total_lines = 0
        self.warning_total_lines = 0
        self.dropped_error_kinds = 0
        self.dropped_warning_kinds = 0

        # 解析状态机
        self.mode = None  # None | undefined | failed_cmds
        self.pending_undefined = None  # {"arch":..., "symbols":[...]}
        self.undefined_lines_left = 0
        self.failed_cmds_indent = False
        self._ignore_next_undefined_footer = False

    # ---------- entry helpers ----------
    def _add_entry(self, store: OrderedDict, key, category, message, origin, file=None, line=None, col=None, extra=None, pattern=None):
        self.seq += 1
        if key in store:
            entry = store[key]
            entry["count"] += 1
            if len(entry["occurrences"]) < MAX_OCCURRENCES_STORED:
                entry["occurrences"].append(
                    {"origin": origin, "file": file, "line": line, "col": col}
                )
            if extra:
                for k, v in extra.items():
                    if k == "symbols" and v:
                        merged = entry.setdefault("symbols", [])
                        for s in v:
                            if s not in merged and len(merged) < MAX_UNDEFINED_SYMBOLS:
                                merged.append(s)
            return False
        entry = {
            "category": category,
            "message": clip(message),
            "pattern": pattern if pattern is not None else normalize_pattern(message),
            "count": 1,
            "first_seq": self.seq,
            "occurrences": [{"origin": origin, "file": file, "line": line, "col": col}],
        }
        if extra:
            entry.update(extra)
        store[key] = entry
        return True

    def add_error(
        self,
        category,
        message,
        origin,
        file=None,
        line=None,
        col=None,
        dedupe_key=None,
        extra=None,
    ):
        self.error_total_lines += 1
        if self.first_error_seq is None:
            self.first_error_seq = self.seq + 1
        norm = normalize_pattern(message)
        key = dedupe_key or (category, file, line, col, norm)
        created = self._add_entry(
            self.errors, key, category, message, origin, file, line, col, extra, pattern=norm
        )
        if created and len(self.errors) > MAX_ERROR_ENTRIES:
            self.errors.popitem(last=False)
            self.dropped_error_kinds += 1
        self.error_patterns[norm] += 1

    def add_warning(self, message, origin, file=None, line=None, col=None):
        self.warning_total_lines += 1
        norm = normalize_pattern(message)
        key = (file, line, norm)
        created = self._add_entry(self.warnings, key, "warning", message, origin, file, line, col, pattern=norm)
        if created:
            if len(self.warnings) > MAX_WARNING_ENTRIES:
                self.warnings.popitem(last=False)
                self.dropped_warning_kinds += 1
            self.warning_patterns[norm] += 1
        else:
            self.warning_patterns[norm] += 1

    # ---------- state machine ----------
    def _finalize_undefined(self):
        if not self.pending_undefined:
            return
        arch = self.pending_undefined["arch"]
        symbols = list(self.pending_undefined["symbols"])
        if self.pending_undefined.get("line_no"):
            file_ = None
            msg = self.pending_undefined["message"]
            key = ("linker_undefined_symbol", arch, tuple(sorted(symbols)), msg)
            self.add_error(
                "linker_undefined_symbol",
                msg,
                "ld",
                dedupe_key=key,
                extra={"symbols": symbols, "arch": arch},
            )
        self.pending_undefined = None

    def _end_special_modes_if_needed(self, probe: str):
        """处理特殊块（Undefined symbols 块 / 失败命令清单）。

        返回 True 表示该行已被特殊块消费；返回 False 表示特殊块已结束，应按常规逻辑继续处理该行。
        """
        s = probe.strip()
        if self.mode == "undefined":
            if UNDEFINED_FOOTER_RE.match(s):
                self._finalize_undefined()
                self.mode = None
                return True
            if s and not probe[:1].isspace():
                # 块被其他内容打断：结算后把当前行交给常规解析
                self._finalize_undefined()
                self.mode = None
                return False
            self.undefined_lines_left -= 1
            if self.undefined_lines_left <= 0:
                self._finalize_undefined()
                self._ignore_next_undefined_footer = True
                self.mode = None
                return True
            if self.pending_undefined:
                m = UNDEFINED_SYMBOL_RE.match(probe)
                if m:
                    sym = m.group(1)
                    syms = self.pending_undefined["symbols"]
                    if sym not in syms and len(syms) < MAX_UNDEFINED_SYMBOLS:
                        syms.append(sym)
            return True
        if self.mode == "failed_cmds":
            if FAILED_CMDS_COUNT_RE.match(s):
                self.mode = None
                return True
            if s and probe[:1].isspace():
                if len(self.failed_commands) < MAX_FAILED_COMMANDS:
                    self.failed_commands.append(clip(s, 200))
                return True
            self.mode = None
            return False
        return False

    def process_line(self, raw_line: str):
        self.line_count += 1
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            return
        # 去掉 CI 常见时间戳前缀（仅用于匹配，证据保留原文）
        probe = TIMESTAMP_PREFIX.sub("", line, count=1)
        stripped = probe.strip()

        # 特殊模式优先
        if self.mode in ("undefined", "failed_cmds"):
            if self._end_special_modes_if_needed(probe):
                return

        # 状态行
        m = STATUS_RE.match(stripped)
        if m:
            self.statuses.append(m.group(1))

        # 失败命令清单标题
        if stripped == FAILED_CMDS_HEADER:
            self.mode = "failed_cmds"
            self.failed_cmds_indent = stripped.startswith(("\t", "    "))
            return

        # Undefined symbols 块开始
        m = UNDEFINED_HEADER_RE.match(stripped)
        if m:
            self._finalize_undefined()
            self._ignore_next_undefined_footer = False
            self.pending_undefined = {
                "arch": m.group(1).rstrip(":"),
                "symbols": [],
                "line_no": self.line_count,
                "message": "未定义符号（架构 %s）" % m.group(1).rstrip(":"),
            }
            self.mode = "undefined"
            self.undefined_lines_left = 200
            return

        if UNDEFINED_FOOTER_RE.match(stripped):
            # 超长 Undefined 块被截断后紧跟的 footer 不再重复记一条
            if self._ignore_next_undefined_footer:
                self._ignore_next_undefined_footer = False
                return
            # 没有 header 的孤立 footer，也记一条
            if self.pending_undefined:
                self._finalize_undefined()
            else:
                self.add_error("linker_undefined_symbol", stripped, "ld")
            return

        # duplicate symbol
        m = DUPLICATE_SYMBOL_RE.match(stripped)
        if m:
            sym = m.group(1)
            self.add_error(
                "linker_duplicate_symbol",
                "重复符号 %s" % sym,
                "ld",
                dedupe_key=("linker_duplicate_symbol", sym),
                extra={"symbols": [sym]},
            )
            return

        # ld 各种行
        m = LD_FRAMEWORK_RE.match(stripped)
        if m:
            name = m.group(1)
            self.add_error(
                "linker_framework",
                "找不到 Framework：%s" % name,
                "ld",
                dedupe_key=("linker_framework", "framework", name),
                extra={"symbols": [name]},
            )
            return
        m = LD_LIBRARY_RE.match(stripped)
        if m:
            name = m.group(1)
            self.add_error(
                "linker_framework",
                "找不到库：%s" % name,
                "ld",
                dedupe_key=("linker_framework", "library", name),
                extra={"symbols": [name]},
            )
            return
        m = LD_WARNING_RE.match(stripped)
        if m:
            self.add_warning(m.group(1), "ld")
            return
        if LD_OTHER_RE.match(stripped):
            body = LD_OTHER_RE.match(stripped).group(1)
            low = body.lower()
            if "symbol(s) not found" in low or "(undefined)" in low:
                # 与 undefined 块配套，不重复记
                return
            if "duplicate symbol" in low:
                return
            if body.startswith("warning:"):
                return
            self.add_error("other_error", body, "ld")
            return

        # 诊断行（file:line:col: error/warning: ...）
        m = DIAG_RE.match(probe)
        if m:
            sev = m.group("sev")
            msg = m.group("msg")
            file_ = clip(m.group("file"), 200)
            ln = int(m.group("line"))
            col = int(m.group("col")) if m.group("col") else None
            if sev in ("error", "fatal error"):
                if any(p in msg.lower() for p in CASCADE_SUMMARY_PATTERNS):
                    return
                cat = classify_message(msg, True)
                self.add_error(
                    cat, msg, "diagnostic", file=file_, line=ln, col=col,
                    dedupe_key=(cat, file_, ln, col, normalize_pattern(msg)),
                )
            elif sev == "warning":
                self.add_warning(msg, "diagnostic", file=file_, line=ln, col=col)
            # note / remark 忽略
            return

        # 测试失败用例
        m = TEST_FAIL_RE.match(stripped)
        if m:
            name = m.group(1)
            duration = m.group(2)
            if len(self.failed_tests) < 200:
                self.failed_tests.append({"name": clip(name, 180), "duration": duration or ""})
            self.add_error(
                "test_failure",
                "测试用例失败：%s" % name,
                "xctest",
                dedupe_key=("test_failure", name),
            )
            return

        # 通用 error: / warning:
        m = GENERIC_ERROR_RE.match(stripped)
        if m:
            msg = m.group("msg").strip()
            low = msg.lower()
            if any(p in low for p in CASCADE_SUMMARY_PATTERNS):
                return
            cat = classify_message(msg, False)
            self.add_error(
                cat,
                msg,
                "xcodebuild" if stripped.startswith("xcodebuild:") else "build",
                dedupe_key=(cat, normalize_pattern(msg)),
            )
            return
        m = GENERIC_WARNING_RE.match(stripped)
        if m:
            msg = m.group("msg").strip()
            if msg and not msg.startswith("The following"):
                self.add_warning(msg, "build")
            return

        # Command X failed with a nonzero exit code（级联现象，单独收集）
        m = CMD_FAIL_RE.match(stripped)
        if m:
            cmd = m.group(1)
            if len(self.failed_commands) < MAX_FAILED_COMMANDS and cmd not in self.failed_commands:
                self.failed_commands.append(clip(cmd, 200))
            return

        # 编译器崩溃的辅助行
        if WHILE_EVAL_RE.match(stripped):
            self.add_error(
                "compiler_crash",
                stripped,
                "swift",
                dedupe_key=("compiler_crash", normalize_pattern(stripped)),
            )
            return

    def finish(self):
        self._finalize_undefined()

    # ---------- report ----------
    def summarize(self):
        errors = list(self.errors.values())
        warnings = list(self.warnings.values())
        counts = Counter(e["category"] for e in errors)
        # 失败命令去重：去掉被更长命令覆盖的短名（Command X failed 只给出 X）
        cleaned_cmds = []
        seen_cmds = set()
        for c in self.failed_commands:
            if c in seen_cmds:
                continue
            if " " not in c and any(o != c and o.startswith(c + " ") for o in self.failed_commands):
                continue
            seen_cmds.add(c)
            cleaned_cmds.append(c)
        last_status = self.statuses[-1] if self.statuses else None
        if errors:
            outcome = "failed"
            outcome_label = "❌ 构建失败"
        elif last_status and last_status.endswith("FAILED"):
            outcome = "failed"
            outcome_label = "❌ 构建失败（日志中未识别到具体错误，可能被截断）"
        elif last_status and last_status.endswith("SUCCEEDED"):
            outcome = "succeeded"
            outcome_label = "✅ 构建成功"
        elif self.failed_tests:
            outcome = "failed"
            outcome_label = "❌ 测试失败"
        else:
            outcome = "unknown"
            outcome_label = "⚠️ 未识别到构建结果标记（日志可能不完整）"
        return {
            "outcome": outcome,
            "outcome_label": outcome_label,
            "last_status": last_status,
            "statuses": self.statuses,
            "line_count": self.line_count,
            "error_kinds": len(errors),
            "error_occurrences": self.error_total_lines,
            "warning_kinds": len(warnings),
            "warning_occurrences": self.warning_total_lines,
            "category_counts": dict(counts),
            "failed_commands": cleaned_cmds,
            "failed_tests": self.failed_tests,
        }

    def to_dict(self):
        summary = self.summarize()
        errors = sorted(self.errors.values(), key=lambda e: e["first_seq"])
        warnings = list(self.warnings.values())
        return {
            "version": VERSION,
            "summary": summary,
            "first_error": errors[0] if errors else None,
            "errors": errors,
            "top_warning_patterns": [
                {"pattern": p, "count": c}
                for p, c in self.warning_patterns.most_common(self.top)
            ],
            "top_error_patterns": [
                {"pattern": p, "count": c}
                for p, c in self.error_patterns.most_common(self.top)
            ],
            "top_warnings": [
                {
                    "file": w["occurrences"][0].get("file"),
                    "line": w["occurrences"][0].get("line"),
                    "message": w["message"],
                    "count": w["count"],
                }
                for w in sorted(warnings, key=lambda x: -x["count"])[: self.top]
            ],
            "dropped_error_kinds": self.dropped_error_kinds,
            "dropped_warning_kinds": self.dropped_warning_kinds,
        }

    def to_markdown(self, source: str) -> str:
        s = self.summarize()
        errors = sorted(self.errors.values(), key=lambda e: e["first_seq"])
        out = []
        out.append("# Xcode 构建日志诊断报告")
        out.append("")
        out.append("- 日志来源：`%s`" % clip(source, 160))
        out.append("- 诊断结果：%s" % s["outcome_label"])
        out.append(
            "- 日志行数：%d ｜ 去重错误：%d（原始 %d 行）｜ 警告：%d 条（去重 %d 条）"
            % (s["line_count"], s["error_kinds"], s["error_occurrences"], s["warning_occurrences"], s["warning_kinds"])
        )
        if s["statuses"]:
            out.append("- 日志中的状态标记：%s" % "、".join(s["statuses"][-4:]))
        out.append("")

        # 结论
        out.append("## 结论（先看这里）")
        out.append("")
        if errors:
            first = errors[0]
            meta = CATEGORIES.get(first["category"], CATEGORIES["other_error"])
            where = self._format_location(first["occurrences"][0])
            out.append(
                "- **首个错误（最可能的根因）**：[%s] %s%s"
                % (meta["label"], first["message"], ("（%s）" % where) if where else "")
            )
            out.append("- 共 %d 个去重错误，涉及 %d 类问题：%s" % (
                s["error_kinds"],
                len(s["category_counts"]),
                "、".join("%s ×%d" % (CATEGORIES.get(k, {"label": k})["label"], v) for k, v in sorted(s["category_counts"].items(), key=lambda kv: -kv[1])),
            ))
            if len(errors) > 1:
                out.append("- 说明：后续错误可能是级联现象，建议**从日志中最早出现的错误开始修**，改完重新构建再看剩余错误。")
            out.append("- 首个错误修复建议：%s" % meta["advice"])
        elif s["outcome"] == "succeeded":
            if s["warning_occurrences"]:
                out.append("- 构建成功，无错误。仍有 %d 条警告，建议关注下方「警告摘要」中的高频项。" % s["warning_occurrences"])
            else:
                out.append("- 构建成功，未发现错误与警告。")
        elif s["failed_tests"]:
            out.append("- 测试失败：%d 个用例（见下方「测试失败用例」）。" % len(s["failed_tests"]))
        elif s["outcome"] == "failed":
            out.append("- 日志标记了构建失败，但没有识别到具体错误行；请确认日志是否被截断，或查看「失败命令清单」定位到具体构建阶段。")
        else:
            out.append("- 没有找到错误，也没有找到 `** BUILD SUCCEEDED/FAILED **` 标记；请确认传入的是完整的 xcodebuild 输出。")
        out.append("")

        # 错误明细
        if errors:
            out.append("## 错误清单（按首次出现顺序）")
            out.append("")
            for idx, e in enumerate(errors, 1):
                meta = CATEGORIES.get(e["category"], CATEGORIES["other_error"])
                out.append("### %d. [%s] %s" % (idx, meta["label"], e["message"]))
                out.append("")
                if e["count"] > 1:
                    out.append("- 出现次数：%d" % e["count"])
                occ0 = e["occurrences"][0]
                where = self._format_location(occ0)
                if where:
                    out.append("- 位置：`%s`" % where)
                if e.get("symbols") and e["category"] in ("linker_undefined_symbol", "linker_framework", "linker_duplicate_symbol"):
                    syms = e["symbols"][:8]
                    more = "" if len(e["symbols"]) <= 8 else " 等共 %d 个" % len(e["symbols"])
                    out.append("- 相关符号/名称：%s%s" % ("、".join("`%s`" % clip(x, 90) for x in syms), more))
                if e["count"] > 1 and len(e["occurrences"]) > 1:
                    first_loc = self._format_location(occ0)
                    others = []
                    for o in e["occurrences"][1:]:
                        loc = self._format_location(o)
                        if loc and loc != first_loc and loc not in others:
                            others.append(loc)
                    if others:
                        out.append("- 其他位置：%s" % "；".join("`%s`" % o for o in others[:3]))
                out.append("- 修复建议：%s" % meta["advice"])
                out.append("")
            if self.top and len(self.error_patterns) > 1:
                out.append("### 高频错误模式")
                out.append("")
                out.append("| 次数 | 错误模式 |")
                out.append("|------|----------|")
                for p, c in self.error_patterns.most_common(self.top):
                    out.append("| %d | %s |" % (c, p.replace("|", "\\|")))
                out.append("")

        # 失败命令清单
        if s["failed_commands"]:
            out.append("## 失败命令清单（级联现象）")
            out.append("")
            out.append("以下构建命令以非零状态退出；它们通常是上面错误的后果，不是根因：")
            out.append("")
            for c in s["failed_commands"]:
                out.append("- `%s`" % c)
            out.append("")

        if s["failed_tests"]:
            out.append("## 测试失败用例")
            out.append("")
            for t in s["failed_tests"][:20]:
                dur = ("（%s）" % t["duration"]) if t["duration"] else ""
                out.append("- `%s`%s" % (t["name"], dur))
            if len(s["failed_tests"]) > 20:
                out.append("- …其余 %d 个见 JSON 输出" % (len(s["failed_tests"]) - 20))
            out.append("")

        # 警告摘要
        if self.warnings:
            out.append("## 警告摘要（Top %d）" % self.top)
            out.append("")
            out.append("| 次数 | 文件:行 | 警告内容 |")
            out.append("|------|---------|----------|")
            top_w = sorted(self.warnings.values(), key=lambda x: (-x["count"], x["first_seq"]))[: self.top]
            for w in top_w:
                o = w["occurrences"][0]
                loc = self._format_location(o) or "-"
                out.append("| %d | `%s` | %s |" % (w["count"], loc.replace("|", "\\|"), clip(w["message"], 160).replace("|", "\\|")))
            out.append("")
            if self.warning_patterns:
                out.append("警告模式 Top %d：%s" % (
                    min(self.top, len(self.warning_patterns)),
                    "；".join("`%s` ×%d" % (clip(p, 80), c) for p, c in self.warning_patterns.most_common(self.top)),
                ))
                out.append("")

        # 下一步
        out.append("## 下一步")
        out.append("")
        if errors:
            out.append("1. 打开首个错误对应的文件与行号，按上面建议修复。")
            out.append("2. 只修不改的结构问题优先，不要一次性重写全部报错。")
            out.append("3. 重新构建并再次运行本脚本：`python3 analyze_build_log.py --input build.log`，直到错误数为 0。")
            out.append("4. 更详细的错误分类与排查路径见 `references/error-catalog.md`。")
        elif s["outcome"] == "succeeded":
            out.append("1. 构建已通过，可以直接继续测试/打包。")
            out.append("2. 如需清理警告，从「警告摘要」的高频项开始。")
        else:
            out.append("1. 确认日志是完整的构建输出（包含 `** BUILD SUCCEEDED/FAILED **`）。")
            out.append("2. 重新运行：`xcodebuild ... 2>&1 | tee build.log`，再用本脚本分析。")
        if self.dropped_error_kinds or self.dropped_warning_kinds:
            out.append("")
            out.append("> 注：日志中唯一错误/警告条目超过上限，已省略 %d 类错误、%d 类警告的明细（计数仍保留）。" % (self.dropped_error_kinds, self.dropped_warning_kinds))
        out.append("")
        return "\n".join(out)

    @staticmethod
    def _format_location(occ):
        if not occ:
            return ""
        f = occ.get("file")
        if not f:
            return ""
        loc = f
        if occ.get("line") is not None:
            loc += ":%s" % occ["line"]
            if occ.get("col") is not None:
                loc += ":%s" % occ["col"]
        return loc


def write_text(path: str, content: str, force: bool):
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
    parser = argparse.ArgumentParser(description="解析 xcodebuild 构建日志并输出诊断报告（本地运行，不联网）")
    parser.add_argument("--input", required=True, help="xcodebuild 日志文件路径；传 - 从标准输入读取")
    parser.add_argument("--out", default="-", help="Markdown 报告输出路径，默认输出到 stdout")
    parser.add_argument("--json-out", default=None, help="可选：结构化 JSON 输出路径")
    parser.add_argument("--top", type=int, default=5, help="警告/模式展示条数，默认 5")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    if args.top < 1 or args.top > 100:
        parser.error("--top 取值范围 1-100")

    analyzer = BuildLogAnalyzer(top=args.top)
    if args.input == "-":
        source = "stdin"
        stream = sys.stdin
        for line in stream:
            analyzer.process_line(line)
    else:
        if not os.path.isfile(args.input):
            sys.stderr.write("错误：找不到日志文件：%s\n" % args.input)
            return 1
        source = args.input
        try:
            with open(args.input, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    analyzer.process_line(line)
        except OSError as exc:
            sys.stderr.write("错误：无法读取日志文件：%s (%s)\n" % (args.input, exc))
            return 1
    analyzer.finish()

    md = analyzer.to_markdown(source)
    write_text(args.out, md, args.force)
    if args.json_out:
        data = analyzer.to_dict()
        write_text(args.json_out, json.dumps(data, ensure_ascii=False, indent=2) + "\n", args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
