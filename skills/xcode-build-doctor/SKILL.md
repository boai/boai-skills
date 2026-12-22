---
name: xcode-build-doctor
description: 解析 Xcode / xcodebuild 构建日志，自动区分根因错误与级联失败、去重合并多架构重复报错、识别签名/依赖/链接/架构/资源等 16 类问题并给出修复建议，输出可归档的诊断报告。当用户说「构建失败」「编译报错」「xcodebuild 报错」「看下这个构建日志」「BUILD FAILED 怎么回事」「签名报错」「No such module」「Undefined symbols」「模拟器找不到」时使用。适用于 iOS / macOS / visionOS 的 Xcode 工程及 CI 构建日志。
version: 1.0.1
triggers:
  - 构建失败
  - 编译报错
  - xcodebuild
  - BUILD FAILED
  - 构建日志
  - 签名错误
  - No such module
  - Undefined symbols
---

# Xcode 构建日志医生

## 解决什么问题

一次失败的构建会在终端刷出几百上千行日志：真正的根因往往只有 1 到 3 个错误，其余都是「级联失败」（`Command SwiftCompile failed with a nonzero exit code`、`emit-module command failed` 之类）。同一错误还会因为 arm64 / x86_64 多架构、单元测试 target 重复出现。

这个 Skill 的原则是：**错误识别和计数由脚本确定性完成，AI 只做根因确认、读代码定位和修复方案。** 脚本单遍流式解析，几秒内给出结论；不联网、不执行日志内容，并对日志中的 Token 等敏感串自动脱敏。

## 何时使用

- 本地 Xcode 或 `xcodebuild` 构建失败，日志太长不知道从哪看
- CI 上构建失败，只有一份构建日志
- 想了解成功构建里有哪些高频警告值得清理
- 需要把构建诊断归档到缺陷单 / 群里同步

**不适用**：Xcode 界面内的实时语法报错（直接看线号即可）；链接器 / 编译器的幽灵问题需要最小复现工程（脚本可帮你缩小到首个错误，但最终仍要复现）。

## 工作流

### 第 1 步：拿到完整日志

本地终端/CI 直接收集：

```bash
# 在工程目录执行，保留完整输出
xcodebuild -workspace DemoCarApp.xcworkspace -scheme DemoCarApp \
  -destination 'platform=iOS Simulator,name=iPhone 17 Pro' build 2>&1 | tee build.log
```

也可以直接粘贴一段构建日志到对话里，由 AI 写入临时文件分析；或把日志保存为文件。

**注意**：日志里不要包含公司真实密钥；脚本会自动脱敏 `Bearer xxx`、`*_TOKEN=xxx`（含 `"引号包裹"` 与 JSON 键值写法 `"api_key": "..."`）、URL 中 `user:pass@` 等模式，但脱敏不是万无一失，分享前仍建议人工扫一眼。

### 第 2 步：运行诊断脚本

```bash
# <skill目录> 换成实际路径；安装后通常是 ~/.claude/skills/xcode-build-doctor
python3 <skill目录>/scripts/analyze_build_log.py \
  --input build.log \
  --out build-diagnosis.md \
  --json-out build-diagnosis.json
```

常用参数：

| 参数 | 说明 |
|------|------|
| `--input` | 日志文件路径；传 `-` 从标准输入读取（支持管道） |
| `--out` | Markdown 报告输出路径，默认输出到 stdout |
| `--json-out` | 可选：结构化 JSON（供 CI 或其他脚本使用） |
| `--top` | 警告/模式展示条数，默认 5，范围 1–100 |
| `--force` | 覆盖已存在的输出文件 |

### 第 3 步：按报告顺序读，先修第一个

报告包含：

1. **结论（先看这里）**：首个错误（最可能的根因）+ 问题分类统计 + 首个错误修复建议
2. **错误清单（按首次出现顺序）**：每条包含类别、出现次数、位置（文件:行:列）、相关符号、修复建议
3. **高频错误模式**：把 `cannot find 'DoorCommand' in scope` / `cannot find 'Foo' in scope` 归一成同一模式，快速看是不是同一个复制粘贴问题
4. **失败命令清单（级联现象）**：`The following build commands failed:` 块，用来定位是哪一步挂的，但通常不是根因
5. **警告摘要（Top N）**：只统计警告，不计算为失败
6. **下一步**

### 第 4 步：AI 做根因确认与修复

读取报告里的**首个错误**对应的源文件（用报告给出的文件:行号，不要猜），按类别深入：

- **编译错误**：读报错行前后 20 行，判断是拼写、类型、可见性还是缺少 `import`
- **No such module**：检查文件所在 target 与 `Package.swift` / Podfile / 工程依赖
- **Undefined symbols**：按符号名搜索代码库确认所属文件/库是否在 target 中；`-ObjC` 参数是否遗漏
- **签名**：检查 `.xcodeproj` 的 `DEVELOPMENT_TEAM`、`PROVISIONING_PROFILE_SPECIFIER`、本机 `security find-identity -v -p codesigning`
- **架构不匹配**：检查依赖产物是否包含模拟器 arm64 slice（`lipo -info` 或 `file`）
- 其余类别见 `references/error-catalog.md`

修复建议必须**可执行**：给出要改的文件、要执行的命令、改完如何验证。不要一次给十条猜测，优先改第一个错误后重新构建。

### 第 5 步：修复后复验

```bash
xcodebuild ... 2>&1 | tee build.log
python3 <skill目录>/scripts/analyze_build_log.py --input build.log --out build-diagnosis.md --force
```

确认报告显示 `✅ 构建成功` 或错误数下降，再继续下一轮。**不要在没有重新运行的情况下声称构建已修复。**

## 报告示例（节选）

```
## 结论（先看这里）

- 首个错误（最可能的根因）：[编译错误] cannot find 'DoorCommand' in scope（Sources/Vehicle/DoorService.swift:24:23）
- 共 4 个去重错误，涉及 3 类问题：编译错误 ×2、链接：未定义符号 ×1、签名与证书 ×1
- 说明：后续错误可能是级联现象，建议从日志中最早出现的错误开始修
```

## 识别范围（16 类）

编译错误、缺少模块、链接未定义符号、找不到 Framework/库、符号重复、签名与证书、依赖解析（SPM/CocoaPods）、运行目标/模拟器、架构不匹配、资源/资产目录/Storyboard、重复产物、输入文件缺失、构建脚本阶段、编译器崩溃、构建环境、测试失败、其他错误。

每类的典型日志特征、排查命令和修复路径见 `references/error-catalog.md`。

## 无本地环境时（飞书 Aily / 纯对话降级模式）

1. 让用户粘贴构建日志中报错的部分（从第一条 `error:` 到 `** BUILD FAILED **`）
2. 按相同规则人工归纳：找最早出现的 `file:line:col: error:` 作为根因，`Command ... failed with a nonzero exit code` 视为级联现象，不当作根因
3. 按类别给出修复建议，并明确说明：**这是降级模式，未经过脚本去重/分类/脱敏，建议回到本地运行脚本复验**
4. 若日志里出现 Token/密钥，提醒用户打码后再分享

## 验证方式

```bash
# <skill目录> 换成实际路径
# 失败日志示例（含编译错误、链接错误、签名错误、多架构重复报错）
python3 <skill目录>/scripts/analyze_build_log.py \
  --input <skill目录>/examples/sample-build-failure.log \
  --out /tmp/diagnosis-fail.md --json-out /tmp/diagnosis-fail.json

# 成功日志示例（只有警告）
python3 <skill目录>/scripts/analyze_build_log.py \
  --input <skill目录>/examples/sample-build-success.log

# 管道输入
cat build.log | python3 <skill目录>/scripts/analyze_build_log.py --input - --out build-diagnosis.md
```

失败示例应识别出：4 个去重错误（编译错误 ×2、未定义符号 ×1、签名 ×1）；首个错误是 `DoorService.swift:24:23` 的 `cannot find 'DoorCommand' in scope`，出现次数 2（多架构重复）。

## 常见错误

| 错误 | 正确做法 |
|------|----------|
| 从最后一条 error 开始修 | 按报告顺序，从**最早出现**的错误开始 |
| 把 `Command X failed with a nonzero exit code` 当根因 | 它是级联现象，看「失败命令清单」定位阶段即可 |
| AI 凭日志猜文件名和行号 | 只用报告给出的 `file:line:col`，必要时打开源文件确认 |
| 直接把含 Token 的 CI 日志贴到外部 | 先用脚本脱敏并人工检查；只分享必要片段 |
| 只改一个错误就宣布修复 | 必须重新构建并再次运行脚本确认 |
| 用启发式规则覆盖所有情况 | 规则分类只是第一步，跨文件问题要读源码确认 |
