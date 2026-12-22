---
name: app-size-audit
description: 体检 iOS IPA / Android APK / .app / .xcarchive / 目录的包体积：按分类拆解构成、找出 Top 大文件与重复文件、识别调试符号残留/大图/多 ABI 等可优化项、对比两个版本的变化并支持体积预算卡口，输出 Markdown 体检报告与 JSON。当用户说「包体积」「IPA 多大」「APK 瘦身」「安装包太大」「体积分析」「哪个文件占空间」「版本对比体积」「app size」「包体优化」时使用。适用于 iOS、Android 客户端与跨端团队。
version: 1.0.0
triggers:
  - 包体积
  - 安装包大小
  - IPA
  - APK
  - 瘦身
  - 体积分析
  - 版本体积对比
  - 包体优化
---

# App 包体积体检

## 解决什么问题

「这个版本怎么又大了 5MB？」「到底哪个文件在占空间？」——手动 `unzip -l` 看几百行路径不现实，重复资源、忘了剥离的 `Debug.swiftmodule`、悄悄引入的 SDK、多 ABI 原生库，往往一两处就占掉十几 MB。

这个 Skill 的原则：**分类统计与差异对比由脚本确定性完成，AI 负责解读、定位来源和给优化方案。** 纯 Python 标准库、本地运行、不联网；只读 zip 元数据（仅读取有 1MB 上限的 `Info.plist`）、**不解压落盘**（不存在 zip 路径穿越或 zip 炸弹风险），几秒钟给出体检报告。

## 何时使用

- 发版前检查 IPA / APK 体积是否在预算内
- 版本迭代后想知道「这次大了多少、大在哪」
- 客户/测试反馈安装包过大，需要快速定位可优化点
- 大促/出海渠道对包体有硬性上限，需要 CI 卡口

**不适用**：Web/小程序打包产物（请用对应构建工具的体积分析）；需要反编译确认某段代码是否被链接的深度分析（本工具给出文件/框架级别，不下钻到符号）。

## 工作流

### 第 1 步：准备输入

支持以下输入，任选其一：

| 输入 | 说明 |
|------|------|
| `.ipa` | 从 Xcode Organizer / `xcodebuild -exportArchive` 导出的安装包 |
| `.apk` | Android 构建产物（含 App Bundle 拆出的 universal APK） |
| `.app` 目录 | DerivedData 或构建产物里的 `.app` |
| `.xcarchive` | 自动定位 `Products/Applications/*.app` |
| 普通目录 | 按文件扩展名做通用统计（如 `Payload/` 目录） |

**不要**把公司真实未公开的安装包上传到外部服务；这个脚本全程在本机运行。

### 第 2 步：运行体检脚本

```bash
# <skill目录> 换成实际路径；安装后通常是 ~/.claude/skills/app-size-audit
python3 <skill目录>/scripts/audit_size.py DemoCarApp.ipa \
  --out size-report.md --json-out size-report.json --top 10
```

带预算（超了可让 CI 失败）：

```bash
python3 <skill目录>/scripts/audit_size.py DemoCarApp.ipa \
  --budget-mb 200 --fail-over-budget --out size-report.md
```

版本对比（`input` 是新版本，`--compare` 是旧版本）：

```bash
python3 <skill目录>/scripts/audit_size.py DemoCarApp-1.1.ipa \
  --compare DemoCarApp-1.0.ipa \
  --budget-mb 200 --out size-compare.md --json-out size-compare.json
```

参数说明：

| 参数 | 说明 |
|------|------|
| `input` | 新版本/待分析包或目录路径 |
| `--compare` | 旧版本路径，与 `input` 对比 |
| `--out` | Markdown 报告输出路径，默认 stdout |
| `--json-out` | 可选：结构化 JSON（CI / 报表用） |
| `--top` | 列表展示条数，默认 10（1–50） |
| `--budget-mb` | 体积预算（MB，按解压后体积判定） |
| `--fail-over-budget` | 超预算时退出码为 2（适合 CI 卡口） |
| `--force` | 覆盖已有输出文件 |

### 第 3 步：读报告，抓重点

单包报告结构：

1. **体检结论**：预算状态 + 调试符号残留 / 重复文件 / 大图 / 多 ABI / 本地化占比等自动提示
2. **体积构成**：按分类列出体积、占比、文件数、占比条
3. **Top N 最大文件**：明确到文件路径
4. **框架 Top（iOS）/ ABI 分布（Android）**
5. **本地化资源 Top（iOS）**
6. **调试符号残留 / 较大图片 / 重复文件**
7. **优化建议**

对比报告结构：**结论** → **分类体积变化** → **新增 / 变大 / 删除 / 变小文件 Top** → **建议**。

### 第 4 步：AI 做解读与优化方案

按报告结果给出**具体、可落地**的建议，不要泛泛而谈：

- **新增大文件**：结合 `git log` / 依赖变更确认来源（新接入 SDK？新资源？），评估是否必须随包
- **重复文件**：先打开重复组确认是否可合并（例如同一图片被多个 bundle 各拷一份）
- **调试符号残留**：指出是哪个框架的 `Modules/*.swiftmodule` 或 `.dSYM`，给打包脚本/配置修改方式
- **大图**：给出 Asset Catalog 压缩、HEIC、降分辨率方案；检查是否缺 `@2x/@3x` 或误放了原图
- **Android 多 ABI**：确认是否仍需 32 位；给 `abiFilters` / App Bundle 方案
- **框架占比高**：检查是否动态库改静态链接、是否把 Swift 运行时打进包、是否可裁剪未用架构
- 更完整的优化清单和配置项见 `references/size-optimization.md`

### 第 5 步：复验

优化/改配置后重新出包并再次运行脚本，确认：
- 预算恢复 ✅，或增量回落到预期范围
- 用 `--compare` 对比优化前后版本，确认体积下降来源正确

**没有重新运行对比之前，不要声称「已瘦身 X MB」。**

## 报告示例（节选）

```
## 体检结论
- ⚠️ 发现调试符号文件：2 个调试符号文件（210.0 KB），发布包不应包含…
- ⚠️ 存在内容完全相同的文件：1 组重复文件，多占 420.0 KB（约 9.1%）。
- ℹ️ 存在较大的图片资源：3 张图片大于 200KB，共 1.0 MB…

## 体积构成
| 分类 | 体积 | 占比 | 文件数 | 分布 |
| 动态框架 | 1.6 MB | 35.5% | 6 | `████░░░░░░` |
| 图片 | 1.1 MB | 23.6% | 4 | `██░░░░░░░░` |
...
```

## 分类口径

**iOS**：主二进制、动态框架、Swift 运行时库、App 扩展、资源目录（Assets.car）、本地化资源（`*.lproj`）、图片、界面资源、字体、音视频、调试符号（`.swiftmodule/.dSYM` 等）、元数据与签名、Payload 之外（SwiftSupport 等）、其他。

**Android**：Dex 代码、原生库（按 ABI 分组）、res 资源、assets 资源、资源索引、元数据与签名、其他。

> 说明：体积统计使用压缩包内记录的**未压缩大小**（近似安装后体积）；`--budget-mb` 也按该口径判定。App Store / Google Play 实际下发体积会因 App Thinning 与渠道压缩略有差异，以商店后台报告为准。

## 无本地环境时（飞书 Aily / 纯对话降级模式）

1. 让用户提供 `unzip -l app.ipa` 或 `unzip -l app.apk` 的输出（或某几个大文件列表）
2. 按相同分类口径手工汇总 Top 文件、重复文件和大类占比
3. 明确说明：**这是降级模式，没有经过脚本的完整统计与预算校验，建议回到本地运行脚本**
4. 不要猜测没提供的文件路径和大小

## 验证方式

```bash
# <skill目录> 换成实际路径
# 生成虚构演示包（DemoCarApp-1.0.ipa / 1.1.ipa / 1.0.apk）
python3 <skill目录>/examples/make_demo_packages.py --out-dir /tmp/size-demo

# 单包体检 + 预算
python3 <skill目录>/scripts/audit_size.py /tmp/size-demo/DemoCarApp-1.0.ipa \
  --budget-mb 8 --out /tmp/size-v1.md --json-out /tmp/size-v1.json

# 版本对比
python3 <skill目录>/scripts/audit_size.py /tmp/size-demo/DemoCarApp-1.1.ipa \
  --compare /tmp/size-demo/DemoCarApp-1.0.ipa --out /tmp/size-compare.md

# Android APK
python3 <skill目录>/scripts/audit_size.py /tmp/size-demo/DemoCarApp-1.0.apk --out /tmp/size-apk.md
```

演示包应识别出：v1.0 IPA 解压后约 4.5 MB；调试符号残留 2 个（210 KB）；1 组重复文件（420 KB）；v1.1 相对 v1.0 增大 1.0 MB（+22.5%），主要来自新增 `AdSDK.framework`（+700 KB）与 `promo_banner@3x.png`。

## 常见错误

| 错误 | 正确做法 |
|------|----------|
| 直接 `unzip` 到某个目录再统计 | 用脚本读 zip 元数据，不解压落盘，既快又安全 |
| 拿压缩包大小判断安装后体积 | 看「解压后总体积」，压缩包体积只作参考 |
| 只看 Top 文件不看分类 | 先看构成占比，再看 Top 文件，效率更高 |
| 版本对比只报总数 | 用 `--compare` 看新增/变大文件，定位增量来源 |
| 把调试用的 `.swiftmodule` 当必需资源 | 发布包应剥离调试符号，dSYM 归档到符号服务器 |
| 优化后不重新测量 | 必须重新打包并运行 `--compare` 复验 |
| 用外部在线工具上传真实 IPA/APK | 本地脚本已覆盖，避免泄露未发布包体 |
