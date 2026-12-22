# iOS 多语言文案体检报告

- 扫描路径：`05-ios-localization-audit/examples`
- 资源表：2 个 ｜ 语言：3 种（en, ja, zh-Hans）
- 基准（源）语言：`en`
- 检查结果：❌ **12** 个错误 ｜ ⚠️ **6** 个警告

## 体检结论（按语言）

| 语言 | 错误 | 警告 |
|------|------|------|
| ja | 6 | 2 |
| zh-Hans | 4 | 3 |
| 代码 | 2 | 1 |

| 问题类型 | 数量 |
|----------|------|
| 缺失翻译 (`missing_translation`) | 4 |
| 格式占位符不匹配 (`format_mismatch`) | 3 |
| 疑似未翻译 (`untranslated`) | 3 |
| 代码引用的 key 不存在 (`code_key_missing`) | 2 |
| 重复 key (`duplicate_key`) | 1 |
| 冗余 key (`extra_key`) | 1 |
| 空文案 (`empty_value`) | 1 |
| 翻译待复核 (`translation_needs_review`) | 1 |
| 缺少复数类别 (`missing_plural_category`) | 1 |
| 代码引用的表不存在 (`table_not_found`) | 1 |

## 优先修复建议

1. **格式占位符不匹配（3）**：运行期可能崩溃或显示错乱，最高优先级修复；确保各语言占位符类型/数量一致，语序调整请使用位置参数（如 `%1$@`）。
2. **重复 key（1）**：同一语言中重复定义会导致实际生效值不确定，删除多余的一条。
3. **缺少复数类别（1）**：补齐 `plural.other` / `plural.one` 等变体，避免运行时回退错乱。
4. **空文案（1）**：补全翻译或确认是否需要删除该 key。
5. **代码引用的 key 不存在（2）**：核对拼写、表名，或补齐源语言文案。
6. **缺失翻译（4）**：按语言把缺失 key 发给翻译/产品补齐。
7. **疑似未翻译（3）**：目标语言与源语言完全相同，人工确认是否为专有名词；不是则补翻译。
8. **冗余 key（1）**：源语言已无对应 key，确认是否废弃后清理。
9. **翻译待复核（1）**：String Catalog 中标记为 needs_review / new / stale，安排复核。

## 错误明细（12）

- [format_mismatch] ja · `Localizable` · `charging.estimate`（`Resources/Localizable.xcstrings`）：位置参数 #1 类型不匹配：源 %@，目标 %d
  - 源：`%1$@ min to %2$@` → 目标：`%1$d 分で %2$@ まで`
- [format_mismatch] ja · `Localizable` · `profile.greeting`（`locales/ja.lproj/Localizable.strings`）：占位符顺序或类型不同：源 %@，目标 %d
  - 源：`Hello, %@` → 目标：`こんにちは、%d さん`
- [format_mismatch] zh-Hans · `Localizable` · `vehicle.battery`（`locales/zh-Hans.lproj/Localizable.strings`）：占位符顺序或类型不同：源 %d，目标 %@
  - 源：`Battery %d%%` → 目标：`电量 %@%%`
- [duplicate_key] zh-Hans · `Localizable` · `tab.home`（`locales/zh-Hans.lproj/Localizable.strings:6`）：重复 key：首次出现在第 5 行，本次出现在第 6 行（后者可能覆盖前者）
- [missing_plural_category] ja · `Localizable` · `trip.items`（`Resources/Localizable.xcstrings`）：缺少复数类别 plural.other
  - 源：`%d trip` → 目标：`%d 件`
- [empty_value] zh-Hans · `Localizable` · `vehicle.remote.ac`（`locales/zh-Hans.lproj/Localizable.strings:8`）：目标语言文案为空
  - 源：`Remote A/C` → 目标：``
- [code_key_missing] 代码 · `Localizable` · `string.literal.missing`（`Sources/VehicleSettingsView.swift:13`）：代码引用的 key 在表 Localizable 的源语言中不存在（拼写错误或漏加文案）
- [code_key_missing] 代码 · `Localizable` · `vehicle.typo.key`（`Sources/VehicleSettingsView.swift:11`）：代码引用的 key 在表 Localizable 的源语言中不存在（拼写错误或漏加文案）
- [missing_translation] ja · `Localizable` · `empty.trips`（`locales/en.lproj/Localizable.strings`）：缺少该语言的翻译（源语言 en）
  - 源：`No trips yet` → 目标：`(缺失)`
- [missing_translation] ja · `Localizable` · `settings.language`（`Resources/Localizable.xcstrings`）：缺少该语言的翻译（源语言 en）
  - 源：`Language` → 目标：`(缺失)`
- [missing_translation] ja · `Localizable` · `settings.title`（`locales/en.lproj/Localizable.strings`）：缺少该语言的翻译（源语言 en）
  - 源：`Settings` → 目标：`(缺失)`
- [missing_translation] zh-Hans · `Localizable` · `empty.trips`（`locales/en.lproj/Localizable.strings`）：缺少该语言的翻译（源语言 en）
  - 源：`No trips yet` → 目标：`(缺失)`

## 警告明细（6）

- [extra_key] zh-Hans · `Localizable` · `legacy.oldKey`（`locales/zh-Hans.lproj/Localizable.strings:19`）：源语言 en 中不存在该 key（冗余/过期）
  - 源：`(无)` → 目标：`旧版文案`
- [untranslated] ja · `Localizable` · `vehicle.status`（`locales/ja.lproj/Localizable.strings:13`）：目标语言文案与源语言 en 完全相同，疑似漏翻译
  - 源：`Vehicle status` → 目标：`Vehicle status`
- [untranslated] zh-Hans · `Localizable` · `common.cancel`（`locales/zh-Hans.lproj/Localizable.strings:13`）：目标语言文案与源语言 en 完全相同，疑似漏翻译
  - 源：`Cancel` → 目标：`Cancel`
- [untranslated] zh-Hans · `Localizable` · `vehicle.unlock`（`Resources/Localizable.xcstrings`）：目标语言文案与源语言 en 完全相同，疑似漏翻译
  - 源：`Unlock` → 目标：`Unlock`
- [translation_needs_review] ja · `Localizable` · `home.greeting`（`Resources/Localizable.xcstrings`）：String Catalog 翻译状态为 needs_review
  - 源：`Welcome, %@` → 目标：`ようこそ、%@`
- [table_not_found] 代码 · `Errors`（`Sources/VehicleSettingsView.swift:15`）：代码引用了表 tableName="Errors"，但未找到对应的多语言资源文件

## 资源表总览

| 表 | 类型 | 源语言 | 语言数 | 源语言 key 数 |
|----|------|--------|--------|---------------|
| `Localizable.strings` | strings | en | 3 | 15 |
| `Resources/Localizable.xcstrings` | xcstrings | en | 3 | 5 |

## 使用说明

- 基准语言：`.strings` 优先 `--source-lang`，否则按 en → Base → zh-Hans 推断；`.xcstrings` 使用文件内 `sourceLanguage`
- 支持 `.strings`（UTF-8 / UTF-16 / 带 BOM）、`.stringsdict`、`.xcstrings`
- 默认跳过 `Pods/`、`Carthage/`、`DerivedData/`、`build/`、`*.framework` 等第三方/构建目录
- CI 接入：`--fail-on error` 或 `--fail-on warning`，有问题时退出码为 2
