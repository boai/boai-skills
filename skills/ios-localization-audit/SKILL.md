---
name: ios-localization-audit
description: 体检 iOS 多语言资源（Localizable.strings / .stringsdict / .xcstrings String Catalog），自动检出缺失翻译、冗余 key、空文案、格式占位符不匹配（%@ / %d / %lld / %1$@，运行期可能崩溃）、复数类别缺失、重复 key、疑似漏翻译、待复核状态，并可扫描 Swift 代码中 NSLocalizedString / String(localized:) 引用的 key 是否存在。当用户说「多语言检查」「国际化检查」「漏翻译」「占位符不匹配」「xcstrings 检查」「strings 检查」「i18n audit」「发版前查多语言」「翻译缺失」时使用。适用于 iOS / macOS App 与海外多语言发版。
version: 1.0.0
triggers:
  - 多语言检查
  - 国际化检查
  - 漏翻译
  - 占位符不匹配
  - xcstrings
  - Localizable.strings
  - i18n
  - 翻译缺失
---

# iOS 多语言文案体检

## 解决什么问题

海外发版前最怕两类多语言事故：

1. **漏翻译 / 空文案 / 硬编码回退**：用户界面出现英文或空白，测试一屏屏点才发现
2. **格式占位符不匹配**：中文写成了 `电量 %@%%`，英文是 `Battery %d%%`，运行时 `String(format:)` 直接崩溃或显示乱码

人工核对 `en.lproj` / `zh-Hans.lproj` / `ja.lproj` / `Localizable.xcstrings` 的几百个 key 不现实。这个 Skill 的原则：**key 对比与占位符分析由脚本确定性完成，AI 负责分类解读、给修复优先级和定位代码。** 纯 Python 标准库、本地运行、不联网；支持 `.strings`（UTF-8 / UTF-16 / BOM）、`.stringsdict`、`.xcstrings`（String Catalog，含复数变体）。

## 何时使用

- 发版前检查多语言资源是否齐全、占位符是否一致
- 新增语言（如出海新增日语、德语、阿拉伯语）后核对翻译覆盖率
- 从 `.strings` 迁移到 `.xcstrings` 后检查状态与缺失
- 代码里 `NSLocalizedString("key")` 拼错 key 导致界面显示原始 key
- 接入 CI：有错误时直接阻塞合入（`--fail-on error`）

**不适用**：非 iOS 平台的多语言格式（Android `strings.xml`、Web JSON 暂不支持）；机器翻译质量评估（只看结构与占位符，不判断译文好坏）。

## 工作流

### 第 1 步：指定扫描路径

`--path` 可以是：

| 输入 | 说明 |
|------|------|
| 工程/资源目录 | 自动递归查找 `*.lproj/*.strings`、`*.lproj/*.stringsdict`、`*.xcstrings` |
| `.lproj` 的父目录 | 如 `Resources/` |
| 单个 `.strings` / `.stringsdict` / `.xcstrings` 文件 | 只分析该文件 |

脚本默认跳过 `Pods/`、`Carthage/`、`DerivedData/`、`build/`、`*.framework`、`*.xcarchive` 等第三方与构建目录，避免噪音。

### 第 2 步：运行体检脚本

```bash
# <skill目录> 换成实际路径；安装后通常是 ~/.claude/skills/ios-localization-audit
python3 <skill目录>/scripts/audit_localization.py \
  --path ./MyApp \
  --code-dir ./MyApp \
  --out localization-report.md \
  --json-out localization-report.json
```

CI 卡口（有 error 时退出码 2）：

```bash
python3 <skill目录>/scripts/audit_localization.py --path ./MyApp --fail-on error
```

参数说明：

| 参数 | 默认 | 说明 |
|------|------|------|
| `--path` | 必填 | 工程/资源目录或单个资源文件 |
| `--source-lang` | 自动 | 基准语言，如 `en` / `zh-Hans`；不传时 `.strings` 按 `en → Base → zh-Hans` 推断，`.xcstrings` 使用文件内 `sourceLanguage` |
| `--code-dir` | 无 | 可选：Swift 源码目录，检查 `NSLocalizedString` / `String(localized:)` / `LocalizedStringResource` 引用的 key 是否存在 |
| `--out` | stdout | Markdown 报告路径 |
| `--json-out` | 无 | 结构化 JSON |
| `--top` | 30 | 错误/警告明细最多展示条数（1–500） |
| `--fail-on` | 无 | `error`：有 error 退出码 2；`warning`：有 error 或 warning 退出码 2 |
| `--force` | 关 | 覆盖已存在输出文件 |

### 第 3 步：读报告，按优先级修复

报告结构：

1. **体检结论（按语言）**：每种语言的错误/警告数 + 问题类型统计
2. **优先修复建议**：按危害排序（占位符不匹配 > 解析错误 > 重复 key > 复数缺失 > 空文案 > 代码引用缺失 > 缺失翻译 > 未翻译 / 冗余 / 待复核）
3. **错误明细 / 警告明细**：每条包含规则、语言、表、key、文件:行号（或 xcstrings 文件）、源文案 → 目标文案
4. **资源表总览**：每个表的类型、源语言、语言数、key 数

### 第 4 步：AI 做修复与说明

- **format_mismatch**：最高优先级。说明源/目标占位符差异（如 `%@` vs `%d`），给修复后的目标文案；需要调整语序时使用位置参数 `%1$@ %2$@`（脚本支持位置参数重排）
- **missing_translation / empty_value**：列出缺失 key 清单按语言分组，便于发给翻译/产品补翻
- **duplicate_key**：指出重复行号，保留哪一条需要结合语义判断
- **missing_plural_category**：补 `plural.one` / `plural.other` 等变体；提醒不同语言的复数规则差异（中文/日文只需要 `other`）
- **untranslated**：人工确认是否为专有名词（OK / VIN / App 等已在白名单），否则补翻译
- **code_key_missing**：定位到 Swift 文件:行号，确认拼写或补齐 key
- 规则明细和排查边界见 `references/localization-checklist.md`

### 第 5 步：复验

修改资源后重新运行：

```bash
python3 <skill目录>/scripts/audit_localization.py --path ./MyApp --code-dir ./MyApp --out localization-report.md --force
```

确认错误清零，或剩余项都有明确说明。**没有重新运行脚本前，不要声称多语言问题已修完。**

## 检查规则一览

| 规则 | 级别 | 说明 |
|------|------|------|
| `format_mismatch` | error | 占位符数量 / 类型 / 顺序不一致（支持 `%@ %d %lld %f %1$@` 等） |
| `parse_error` | error | `.strings` 语法错误（缺 `=` / 引号 / 分号）、`stringsdict`/`xcstrings` 解析失败 |
| `duplicate_key` | error | 同一语言中重复定义的 key |
| `code_key_missing` | error | 代码引用的 key 不在源语言表（支持 `NSLocalizedString` / `String(localized:)` / `LocalizedStringResource`，识别 `tableName:` 与 `table:`） |
| `missing_translation` | error | 源语言有、目标语言没有的 key |
| `empty_value` | error | 空文案（含仅空白） |
| `missing_plural_category` | error / warning | 缺少 `plural.other` / `plural.one` 等复数类别（xcstrings variations 与 `.stringsdict` 均检查） |
| `extra_key` | warning | 目标语言有、源语言没有的 key |
| `untranslated` | warning | 目标文案与源语言完全相同（长度 > 3、含字母） |
| `translation_needs_review` | warning | xcstrings 状态为 `needs_review` / `new` |
| `table_not_found` | warning | 代码 `tableName` 对应的资源表不存在 |

## 报告示例（节选）

```
- 检查结果：❌ 12 个错误 ｜ ⚠️ 6 个警告
- [format_mismatch] ja · Localizable · profile.greeting（locales/ja.lproj/Localizable.strings）：
  占位符顺序或类型不同：源 %@，目标 %d
  - 源：Hello, %@ → 目标：こんにちは、%d さん
- [missing_translation] ja · Localizable · settings.title：缺少该语言的翻译（源语言 en）
```

## 无本地环境时（飞书 Aily / 纯对话降级模式）

1. 让用户粘贴源语言与目标语言的 `.strings` 内容（或 xcstrings 片段）
2. 按相同规则人工对比 key 集合、逐条检查占位符（`%@` / `%d` / `%1$@` 等）、空值、相同文案、重复 key
3. 明确说明：**这是降级模式，未经过脚本的完整文件遍历、编码识别与复数变体检查，建议回到本地运行脚本**
4. 输出修改后的文案时用代码块给出完整 `"key" = "value";` 行，方便直接粘贴

## 验证方式

```bash
# <skill目录> 换成实际路径
python3 <skill目录>/scripts/audit_localization.py \
  --path <skill目录>/examples \
  --code-dir <skill目录>/examples/Sources \
  --out /tmp/localization-report.md --json-out /tmp/localization-report.json
```

示例数据应识别出：12 个错误（3 处占位符不匹配、1 处重复 key、1 处空文案、1 处复数类别缺失、4 处缺失翻译、2 处代码引用 key 不存在）与 6 个警告（3 处疑似未翻译、1 处冗余 key、1 处待复核、1 处表不存在）。

## 常见错误

| 错误 | 正确做法 |
|------|----------|
| 只用 `grep` 对比 key 数量 | 用脚本按表 + 语言逐 key 对比，并检查占位符与重复 |
| 忽略占位符类型，只数个数 | `%@` 和 `%d` 个数相同但类型不同也会崩溃，必须比较类型 |
| 把位置参数重排当成错误 | `%1$@ %2$@` ↔ `%2$@ %1$@` 是合法语序调整，脚本不会误报 |
| 把专有名词相同当漏翻译 | 脚本已内置短词白名单（OK/VIN/App 等）；其它相同项需人工确认 |
| 认为中文 / 日文需要 `plural.one` | 中/日/韩等语言只需要 `other`，脚本已按语言区分 |
| 直接修改 `.xcstrings` 的 JSON 而不校验 | 改完重新运行脚本，确认 JSON 可解析、状态与复数完整 |
| 只检查 `.strings` 忽略 `InfoPlist.strings` / `.stringsdict` | 脚本会扫描所有 `*.lproj` 下的 `.strings` 与 `.stringsdict` |
