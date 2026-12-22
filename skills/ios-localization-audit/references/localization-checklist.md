# 多语言检查参考清单

> 配合 `scripts/audit_localization.py` 的报告使用。

## 一、格式占位符速查

iOS 的 `String(format:)` / `NSLocalizedString` 使用 printf 风格占位符：

| 占位符 | 类型 | 常见错误 |
|--------|------|----------|
| `%@` | 对象（String / NSNumber 包装等） | 与 `%d` 混用 → 乱码或崩溃 |
| `%d` / `%i` | Int32（`Int` 在 64 位设备上应使用 `%ld`） | 用 `%d` 打印 `Int` 可能截断；建议 `%ld` 或 `%lld` |
| `%ld` / `%lld` | long / long long | 与 `%d` 混用 |
| `%f` | Double / Float | 用 `%d` 打印浮点数 |
| `%1$@`、`%2$d` | 位置参数 | 语序调整必须使用位置参数；编号不能越界或重复使用不同类型 |
| `%%` | 字面量百分号 | 不占参数，别漏写 |

**语序调整示例**

```strings
// en
"trip.distance" = "%1$@ km · %2$@ min";
// zh-Hans（合法：使用位置参数重排）
"trip.distance" = "%2$@ 分钟 · %1$@ 公里";
// ja（错误：类型不匹配）
"trip.distance" = "%1$d km · %2$@ min";
```

脚本规则：

- 两侧都无位置参数时：按顺序比较类型，顺序或类型不同都报错
- 任一侧使用位置参数时：按类型多重集合比较（允许重排），并检查编号范围
- 数量不同必报错；`%%` 自动忽略

## 二、各语言复数规则（String Catalog variations / stringsdict）

| 语言 | 需要的类别 |
|------|-----------|
| 英语、德语、西语、法语、意语、葡语、荷兰语、北欧等 | `one`, `other` |
| 中文、日文、韩文、泰语、越南语、印尼语、马来语 | 仅 `other` |
| 俄语、波兰语、乌克兰语、捷克语、斯洛伐克语 | `one`, `few`, `many`, `other`（部分还有 `other` 细节） |
| 阿拉伯语 | `zero`, `one`, `two`, `few`, `many`, `other` |
| 威尔士语等 | 还有 `zero`/`two`/`few`/`many` 等 |

脚本默认要求 `plural.other` 必须存在；源语言有 `plural.one` 且目标语言属于需要单数的语言时要求 `plural.one`；其他类别缺失报 warning，需人工按上表确认。

String Catalog 中复数片段结构：

```json
"trip.items": {
  "localizations": {
    "en": {
      "variations": {
        "plural": {
          "one": { "stringUnit": { "state": "translated", "value": "%d trip" } },
          "other": { "stringUnit": { "state": "translated", "value": "%d trips" } }
        }
      }
    }
  }
}
```

## 三、`.strings` 格式与编码注意

- 支持 UTF-8、UTF-16（带/不带 BOM，Xcode 老工程常见）
- 注释：`/* ... */` 与 `// ...`
- 每行 `"key" = "value";`，缺少分号 / 引号未闭合 / 缺少 `=` 会报 `parse_error`
- 转义：`\"`、`\\`、`\n`、`\t`、`\uXXXX`
- 同一个 key 出现多次：后出现的可能覆盖前者（或行为未定义），必须清理
- `InfoPlist.strings`、`Errors.strings` 等按文件名分表；`tableName` 需与文件名（不含扩展名）一致

## 四、xcstrings 状态说明

| state | 含义 | 脚本处理 |
|-------|------|----------|
| `translated` | 已翻译 | 正常 |
| `needs_review` | 标记为需复核 | warning |
| `new` | 新提取，待翻译 | warning |
| `stale` | key 可能已废弃 | warning（源语言条目） |
| 缺失该语言 | 未翻译 | error `missing_translation` |

`extractionState` 为 `stale` 的 key 提示可能已从代码中删除，可考虑清理。

## 五、疑似漏翻译（untranslated）判定

- 目标文案与源语言**完全相同**（去首尾空白）
- 长度 > 3 且包含字母
- 不在白名单：`OK`、`VIN`、`GPS`、`ID`、`USB`、`AC`、`OTA`、`SIM`、`PIN`、`API`、`URL`、`SOS`、`Wi-Fi`、`App` 等
- 待人工确认：品牌名、专有名词、术语缩写可能确实相同；其余请补翻译

## 六、Swift 代码引用检查（`--code-dir`）

脚本扫描：

- `NSLocalizedString("key", comment: ...)`（可选 `tableName: "Xxx"`）
- `String(localized: "key")` / `LocalizedStringResource("key")`

检查规则：

- 代码引用的 key 不在对应表的源语言中 → error `code_key_missing`
- 代码指定的 `tableName` 在工程里找不到对应表 → warning `table_not_found`

**限制**：SwiftUI `Text("...")` 使用 `LocalizedStringKey` 隐式查表，脚本不扫描；动态拼接的 key（`NSLocalizedString("status_\(code)")`）也无法静态校验，建议为动态 key 建立白名单或改用枚举。

## 七、建议的 CI / 发版流程

1. 每次 PR 改了 `.strings` / `.xcstrings` 时运行 `--fail-on error`
2. 发版前运行一次全量检查，把缺失清单按语言导出给翻译团队
3. 翻译回填后复跑；确认 format_mismatch / empty_value / missing_translation 为 0
4. 对 `untranslated` 与 `extra_key` 做人工 triage，不直接阻塞 CI
5. 新语言上线前用模拟器切换到该语言（`-AppleLanguages (ja)`）做一次冒烟截图核对
