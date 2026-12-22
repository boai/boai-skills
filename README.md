# 🧰 boai skills

[![version](https://img.shields.io/badge/version-1.8.0-blue.svg)](#版本)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows-blue.svg)](#)
[![Platform: macOS](https://img.shields.io/badge/Platform-macOS-silver.svg)](#)

> Claude Code 插件 · 实用技能合集，持续更新

## 安装

先把本仓库添加为 marketplace（只需做一次）：

```
/plugin marketplace add boai/boai-skills
```

> 私有仓库会自动走你本机已有的 git 凭证（和 `git clone` 一样），**无需手动 clone 代码**。

### ⭐ claude-token-tracker —— 自动 token 统计（无需触发词）

```
/plugin install claude-token-tracker@boai-skills
```

装完后**重启 Claude Code**（或 `/reload-plugins`）。之后**正常对话即可，每轮回答结束会自动打印 token 统计**（当前对话 / 今日 / 本月 / 历史全部）——它是一个 Stop hook，**不需要你说任何提示词**。

### 其他技能（提到触发词时启用）

整包安装全部技能：

```
/plugin install boai-skills@boai-skills
```

按技能名安装（任装一个都会得到全部技能 —— 这些条目指向同一份清单，版本号也共用同一个）：

| 技能 | 安装命令 |
|------|----------|
| 📝 boai-article-writer | `/plugin install boai-article-writer@boai-skills` |
| 🎬 boai-film-review | `/plugin install boai-film-review@boai-skills` |
| ✈️ boai-travel-guide | `/plugin install boai-travel-guide@boai-skills` |
| 🍜 boai-city-food | `/plugin install boai-city-food@boai-skills` |
| 🧹 sogou-ad-killer | `/plugin install sogou-ad-killer@boai-skills` |
| 🔧 360-cleaner | `/plugin install 360-cleaner@boai-skills` |
| 💬 mac-wechat-dual-instance | `/plugin install mac-wechat-dual-instance@boai-skills` |
| 🔒 mac-wechat-anti-recall | `/plugin install mac-wechat-anti-recall@boai-skills` |
| 🔍 code-review-report | `/plugin install code-review-report@boai-skills` |
| 📋 qa-release-note | `/plugin install qa-release-note@boai-skills` |
| ✅ regression-checklist | `/plugin install regression-checklist@boai-skills` |
| 🧪 prd-to-testcases | `/plugin install prd-to-testcases@boai-skills` |
| 🧩 api-to-swift-model | `/plugin install api-to-swift-model@boai-skills` |
| 🩺 xcode-build-doctor | `/plugin install xcode-build-doctor@boai-skills` |
| 📦 app-size-audit | `/plugin install app-size-audit@boai-skills` |
| 🌐 har-network-audit | `/plugin install har-network-audit@boai-skills` |
| 🔀 openapi-breaking-diff | `/plugin install openapi-breaking-diff@boai-skills` |
| 🌏 ios-localization-audit | `/plugin install ios-localization-audit@boai-skills` |

装完执行 `/reload-plugins` 让当前会话立即生效（或重启 Claude Code）。要卸载或管理已装插件，打开 `/plugin` 面板即可。

## 收录内容

### ⚙️ 自动运行（hook，无需触发词）

| 插件 | 说明 | 启用方式 |
|------|------|----------|
| 📊 **claude-token-tracker** | 每轮回答结束自动显示 token 用量：当前对话 / 今日 / 本月 / 历史全部，各含明细+合计 | 装完重启即自动运行 |

### 🌐 通用 / 内容创作（技能，提到触发词时启用）

| 技能 | 说明 | 触发词 |
|------|------|--------|
| 📝 **boai-article-writer** | 微信公众号文章全流程：选题调研→文章撰写→配图→封面设计→发布检查 | `写文章` `公众号文章` `写一篇文章` |
| 🎬 **boai-film-review** | 公众号"博爱光影"影评全流程：选题调研→分类归档→撰写→配图→封面设计→发布检查 | `写影评` `公众号影评` `博爱光影` |

### ✈️ 出行（技能，提到触发词时启用）

| 技能 | 说明 | 触发词 |
|------|------|--------|
| ✈️ **boai-travel-guide** | 旅游攻略生成：行程编排 + 联网调研（路线/充电/景点/美食/住宿/预算）+ 精排版 PDF 交付，支持电车自驾充电规划 | `旅游攻略` `自驾` `周末去哪玩` `X日游` `行程规划` |

### 🍜 城市美食（技能，提到触发词时启用）

| 技能 | 说明 | 触发词 |
|------|------|--------|
| 🍜 **boai-city-food** | 一句话搜一座城市最好吃的美食：按区域整理，星级推荐 + 店名/地址/菜价/人均，PDF 交付 | `美食推荐` `有什么好吃的` `必吃` `探店` |

### 🛠 研发 / 测试（技能，提到触发词时启用）

| 技能 | 说明 | 触发词 |
|------|------|--------|
| 🔍 **code-review-report** | 代码评审报告生成器：分支差异/粘贴代码 → 按阻断/严重/建议/好评分级，带可校验的文件行号 | `代码评审` `code review` `评审这个分支` `合并前检查` |
| 📋 **qa-release-note** | 提测说明生成器：Git 提交 → 测试可直接执行的提测单，含改动清单/影响面/测试重点/回滚方案 | `提测` `提测说明` `提测单` `发版说明` |
| ✅ **regression-checklist** | 回归测试清单生成器：改动文件 + 模块地图 → P0-P2 优先级、验证步骤和结果列的 Excel 清单 | `回归测试` `回归清单` `影响范围` `要回归什么` |
| 🧪 **prd-to-testcases** | 需求文档转测试用例：PRD → 正常/异常/边界/权限/兼容五类用例 + 覆盖矩阵 + 待确认问题 | `测试用例` `需求转用例` `PRD 拆用例` `用例覆盖` |
| 🧩 **api-to-swift-model** | 接口文档转 Swift 模型：OpenAPI/Swagger 或 JSON 样本 → Codable + Mock + 请求骨架 + 编译校验 | `接口转模型` `JSON 转 Swift` `生成 Codable` `OpenAPI` `Mock` |
| 🩺 **xcode-build-doctor** | Xcode 构建日志医生：区分根因错误与级联失败、去重多架构报错、识别 16 类构建问题并给出修复建议，输出诊断报告 | `构建失败` `编译报错` `xcodebuild 报错` `构建日志` `签名报错` |
| 📦 **app-size-audit** | 包体积体检：iOS IPA / Android APK / .app / .xcarchive 按分类拆解构成、找 Top 大文件与重复文件、优化项、版本对比与预算卡口 | `包体积` `IPA 多大` `APK 瘦身` `安装包太大` `体积分析` |
| 🌐 **har-network-audit** | HAR 抓包审计：错误/慢请求/重复调用/大响应未压缩/缓存缺失/明文 HTTP，并对敏感参数与个人信息做脱敏审计 | `分析 HAR` `抓包分析` `接口慢` `网络请求体检` `抓包脱敏` |
| 🔀 **openapi-breaking-diff** | OpenAPI 契约对比：识别接口删除、字段增删/类型变化、枚举移除等破坏性变更，给出位置与迁移建议，支持 CI 卡口 | `接口对比` `破坏性变更` `OpenAPI diff` `接口兼容性` `Swagger diff` |
| 🌏 **ios-localization-audit** | iOS 多语言体检：缺失翻译、冗余 key、空文案、占位符不匹配、复数缺失、待复核状态，并可扫描 Swift 代码引用 | `多语言检查` `国际化检查` `漏翻译` `占位符不匹配` `xcstrings 检查` |

### 🪟 Windows

| 技能 | 说明 | 触发词 |
|------|------|--------|
| 🧹 **sogou-ad-killer** | 扫描所有搜狗产品，手动勾选关闭广告，一键全禁预设 | `去搜狗广告` `sogou ad killer` `管理搜狗` |
| 🔧 **360-cleaner** | 扫描系统所有360产品，手动勾选卸载，含快捷预设 | `清理360` `卸载360` `管理360` |

### 🍎 macOS

| 技能 | 说明 | 触发词 |
|------|------|--------|
| 💬 **mac-wechat-dual-instance** | 微信双开/多开，无需禁SIP，原生Apple Silicon | `微信双开` `微信分身` `wechat dual` |
| 🔒 **mac-wechat-anti-recall** | 微信防撤回，全消息类型支持，附带去日志/去更新 | `微信防撤回` `anti recall` `anti revoke` |

## 版本

**对外只有一个版本号**（下面的「对外发布版本」）——由仓库根的 `.claude-plugin/plugin.json` 决定，也是驱动自动更新的唯一依据。各技能的版本号属于**内部记录**，不影响用户看到或拿到的版本。

> 为什么不做「每个技能一个版本」？官方规则里 marketplace 条目的 `version` 会被 `plugin.json` **静默覆盖**（`claude plugin validate` 会警告），而本仓库所有技能条目都指向同一份清单 —— 一个市场同一时刻只对外提供一个版本。

<!-- versions:start -->

**对外发布版本：`1.8.0`** — 用户安装/更新时看到的版本，也是驱动更新的唯一版本号。
整包与全部技能条目共用它；发版时改它，用户下次自动收到更新。

独立插件（拥有自己的 `plugin.json`，版本独立生效）：

| 插件 | 版本 |
| --- | --- |
| `claude-token-tracker` | 1.0.1 |

各技能内部版本（仅记录该技能自身迭代，**不影响用户看到的版本**）：

| 技能 | 内部版本 |
| --- | --- |
| `360-cleaner` | 1.0.0 |
| `api-to-swift-model` | 1.0.0 |
| `app-size-audit` | 1.0.0 |
| `boai-article-writer` | 2.3.0 |
| `boai-city-food` | 1.0.0 |
| `boai-film-review` | 2.4.0 |
| `boai-travel-guide` | 1.0.0 |
| `code-review-report` | 1.0.0 |
| `har-network-audit` | 1.0.0 |
| `ios-localization-audit` | 1.0.0 |
| `mac-wechat-anti-recall` | 1.0.0 |
| `mac-wechat-dual-instance` | 1.0.0 |
| `openapi-breaking-diff` | 1.0.0 |
| `prd-to-testcases` | 1.0.0 |
| `qa-release-note` | 1.0.0 |
| `regression-checklist` | 1.0.0 |
| `sogou-ad-killer` | 1.0.0 |
| `xcode-build-doctor` | 1.0.0 |

<!-- versions:end -->

**递增规则**

| 改动 | 版本动作 | 例子 |
|------|----------|------|
| 新增技能、大改流程 | minor +1 | 1.6.0 → 1.7.0 |
| 修 bug、补细节 | patch +1 | 1.7.0 → 1.7.1 |
| 破坏性变更（改目录/触发词不兼容） | major +1 | 1.7.1 → 2.0.0 |

**改版本号（别手工改，用脚本）**

```bash
./scripts/bump-version.sh list                                  # 查看所有版本
./scripts/bump-version.sh release 1.7.0                         # 发版：改对外版本并同步 README
./scripts/bump-version.sh skill mac-wechat-anti-recall 1.0.1     # 记一次内部技能版本（对外不变）
./scripts/bump-version.sh plugin claude-token-tracker 1.1.0      # 独立插件自己的版本
./scripts/bump-version.sh sync                                  # README 版本区与源头不一致时，补一次
```

两个要点：

- **`release` 是唯一让用户拿到新版本的动作** —— 它改 `plugin.json` 的 version（Claude Code 用这个值判断要不要更新）。只 push 代码不改 version，用户会一直停在旧版本。
- **`skill` 只动内部记录**，用户完全无感。

## 目录结构

```plaintext
boai-skills/
├── .claude-plugin/
│   ├── marketplace.json      # 市场清单：整包 + 各技能/插件可单独安装
│   └── plugin.json           # 整包 plugin 清单（18 个触发式技能）· **对外版本号在这里**
├── plugins/
│   └── claude-token-tracker/ # 自动 token 统计（Stop hook 插件）
│       ├── .claude-plugin/plugin.json
│       ├── hooks/hooks.json
│       └── scripts/token-usage-summary.py
├── skills/                   # 触发式技能
│   ├── boai-article-writer/SKILL.md
│   ├── boai-film-review/SKILL.md
│   ├── boai-travel-guide/
│   │   ├── SKILL.md
│   │   ├── assets/guide_template.html   # 攻略 PDF 精排版模板
│   │   └── scripts/html2pdf.sh          # 无头 Chrome 转 PDF
│   ├── sogou-ad-killer/SKILL.md
│   ├── 360-cleaner/SKILL.md
│   ├── mac-wechat-dual-instance/SKILL.md
│   ├── mac-wechat-anti-recall/SKILL.md
│   ├── code-review-report/          # 代码评审报告（脚本/检查清单/示例）
│   ├── qa-release-note/             # 提测说明生成
│   ├── regression-checklist/        # 回归测试清单（模块地图 + Excel）
│   ├── prd-to-testcases/            # 需求转测试用例
│   ├── api-to-swift-model/          # 接口转 Swift 模型
│   ├── xcode-build-doctor/          # Xcode 构建日志诊断
│   ├── app-size-audit/              # iOS / Android 包体积体检
│   ├── har-network-audit/           # HAR 抓包与脱敏审计
│   ├── openapi-breaking-diff/       # OpenAPI 破坏性变更对比
│   └── ios-localization-audit/      # iOS 多语言资源体检
├── scripts/                  # 维护脚本
│   ├── sogou_ad_killer.ps1          # 搜狗去广告（Windows PowerShell）
│   └── bump-version.sh              # 版本号工具（发版 / 内部技能版本 / README 同步）
├── README.md
└── LICENSE
```

## 许可

MIT License
