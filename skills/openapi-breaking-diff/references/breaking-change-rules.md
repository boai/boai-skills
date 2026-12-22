# 破坏性变更判定规则

> 配合 `scripts/diff_openapi.py` 的输出使用。报告中每条变更有 `rule` 标识，对应下表。

## 判定视角

- **客户端视角**（App 调后端）：旧客户端（使用旧版模型）调用新接口是否会出错。
- **请求方向（request）**：客户端发出的数据按新契约是否仍合法。
- **响应方向（response）**：服务端返回的数据按旧客户端模型是否仍能正确解析。

## 规则表

### A. 接口级

| Rule | 级别 | 条件 | 说明 |
|------|------|------|------|
| `endpoint_removed` | breaking | 旧有接口的方法+路径在新版不存在 | 旧客户端调用直接 404/405 |
| `endpoint_added` | nonbreaking | 新增方法+路径 | 兼容 |
| `endpoint_deprecated` | nonbreaking | `deprecated: false → true` | 提醒评估迁移 |

### B. 参数级（query / header / path / cookie）

| Rule | 级别 | 条件 | 说明 |
|------|------|------|------|
| `param_added_required` | breaking | 新增参数且 `required: true` | 旧客户端不带会 400 |
| `param_added_optional` | nonbreaking | 新增可选参数 | 兼容 |
| `param_required_changed` | breaking | 参数 `required: false → true` | 旧调用方不传会失败 |
| `param_removed` | warning | 参数被移除 | 需确认服务端是否仍接受旧参数 |
| `param_type_changed` | breaking | 参数类型变化 | 编码/校验会失败 |
| `field_format_changed` | warning | 参数 `format` 变化 | 如 int32→int64、date→date-time |
| `enum_value_removed` | breaking | 请求枚举移除值 | 仍发送旧值的客户端被拒绝 |
| `enum_value_added` | nonbreaking | 请求枚举新增值 | 兼容 |
| `constraint_tightened` | warning | `minimum/maximum/minLength/maxLength/minItems/maxItems/pattern` 收紧或新增 | 旧客户端数据可能越界 |

### C. 请求体 / 字段（direction = request）

| Rule | 级别 | 条件 | 说明 |
|------|------|------|------|
| `request_body_required` / `request_body_required_changed` | breaking | 新增必填请求体 / 可选→必填 | 旧客户端不带 body 失败 |
| `request_body_added` | nonbreaking | 新增可选请求体 | 兼容 |
| `request_body_removed` | warning | 请求体被移除 | 确认服务端是否仍接受旧 body |
| `request_media_type_changed` | breaking | 移除了旧版支持的 `content` 类型（新增并列类型属兼容） | 解析/绑定失败 |
| `request_schema_removed` | breaking | 同一 media type 下请求 schema 被移除 | 校验/解析失败 |
| `request_field_added_required` | breaking | 请求体新增必填字段 | 旧客户端不传会失败 |
| `field_added` | nonbreaking | 请求体新增可选字段 | 兼容 |
| `request_field_removed` | warning | 请求字段被移除 | 严格校验的服务端可能拒绝旧请求 |
| `field_became_required` | breaking | 请求字段 可选→必填 | 同上 |
| `field_became_optional` | nonbreaking | 请求字段 必填→可选 | 放宽 |
| `field_nullable_tightened` | breaking | 请求字段 `nullable: true → false` | 旧客户端传 null 会失败 |
| `field_nullable_relaxed` | nonbreaking | 请求字段 `nullable: false → true` | 放宽 |
| `field_type_changed` | breaking | 字段类型变化 | 类型不匹配 |
| `field_format_changed` | warning | 字段 format 变化 | 解析精度/格式风险 |
| `enum_value_removed` | breaking | 请求枚举移除值 | 同上 |
| `enum_value_added` | nonbreaking | 请求枚举新增值 | 兼容 |
| `constraint_tightened` | warning | 约束收紧 | 同上 |
| `additional_properties_restricted` | warning | 对象改为 `additionalProperties: false` | 携带额外字段的旧请求可能被拒绝 |
| `composition_changed` | warning | `oneOf` / `anyOf` 结构变化 | 人工确认 |

### D. 响应（direction = response）

| Rule | 级别 | 条件 | 说明 |
|------|------|------|------|
| `response_field_removed` | breaking | 响应字段被删除 | 旧客户端强解包解码失败；依赖逻辑失效 |
| `response_field_added` | nonbreaking | 响应新增字段 | 一般忽略未知字段（Swift `Codable` 默认忽略） |
| `field_became_optional_response` | breaking | 响应字段 必填→可选 | 字段可能缺失，强解包失败 |
| `field_became_required_response` | nonbreaking | 响应字段 可选→必填 | 服务端保证返回 |
| `field_nullable_tightened` | breaking | 响应字段 非空→可空 | 可能返回 null，非可选解码失败 |
| `field_nullable_relaxed` | nonbreaking | 响应字段 可空→非空 | 服务端保证非空 |
| `field_type_changed` | breaking | 响应字段类型变化 | 解码失败/精度丢失 |
| `field_format_changed` | warning | 响应字段 format 变化 | 如 date-time → date |
| `enum_value_added_response` | warning | 响应枚举新增值 | 旧客户端严格枚举可能解码失败；建议未知值兜底 |
| `enum_value_removed_response` | nonbreaking | 响应枚举移除值 | 服务端不再返回该值 |
| `response_removed` | 2xx breaking / 其他 warning | 响应状态码移除 | 2xx 移除影响正常路径；4xx/5xx 多为清理文档 |
| `response_added` | nonbreaking | 新增响应状态码 | 兼容 |
| `response_media_type_changed` | breaking | 移除了旧版支持的 `content` 类型（新增并列类型属兼容） | 客户端解析器不匹配 |
| `response_schema_removed` | 2xx breaking / 其他 warning | 响应 `content` 或某 media type 的 schema 被整体移除 | 旧客户端依赖响应字段解析 |
| `response_schema_added` | nonbreaking | 响应从无 `content` 变为声明了 `content` | 兼容 |
| `const_changed` | 请求新增/变更 breaking；响应值变更 breaking；移除 nonbreaking | `const` 约束变化 | 按旧常量构造/判断会失败 |
| `additional_properties_restricted` | warning | 响应对象收紧额外字段 | 依赖额外字段的客户端可能受影响 |
| `composition_changed` | warning | `oneOf` / `anyOf` 变化 | 人工确认 |

### E. 其他

| Rule | 级别 | 条件 |
|------|------|------|
| `schema_unresolved` | warning | `$ref` 无法解析（非 `#/` 本地引用或路径写错） |
| `schema_expansion_limit` | warning | schema 展开节点数超过上限（100000），部分深层结构未参与对比 |

## 规范化处理说明

脚本在对比前会对 schema 做归一化，避免误报：

1. **解析 `$ref`**：将 `#/components/schemas/X`、`#/definitions/X` 等本地引用展开为结构；
2. **合并 `allOf`**：属性合并、`required` 取并集、`enum` 取交集；`$ref` 带 siblings 时按覆盖语义合并；
3. **统一可空**：支持 OpenAPI 3.0 的 `nullable: true` 与 3.1 的 `type: [T, "null"]`；
4. **忽略非结构字段**：`description`、`summary`、`example`、`title`、`default`、`x-*` 不参与比较；
5. **递归 schema**：遇到已经展开过的 `$ref` 不再递归，用 `cycle` 标记避免死循环；
6. **结构相等判定**：`oneOf`/`anyOf` 用规范化后的 canonical JSON 比较，键顺序不影响结果；
7. **媒体类型集合**：按媒体类型（忽略 `; charset=...` 参数）保存各自的 schema；只有**移除**旧类型才算破坏性，新增并列类型（如保留 `text/plain` 同时新增 `application/json`）不误报；有多个公共类型时逐类型对比；
8. **共享 `$ref` 与扇出保护**：归一化结果按 `$ref` 缓存（含循环引用的 schema 不缓存），对比时同一对 schema 只比较一次，并设置节点预算，避免共享引用扇出导致指数级遍历；
9. **独立 required / const**：对象即使没有 `properties` 声明，`required` 集合变化也会按方向判定；`const` 变化按枚举单值处理。

## 已知边界

- 只处理 OpenAPI 3.x 与 Swagger 2.0；不处理 3.1 的 `webhooks`、`if/then/else`、`dependentSchemas` 等高级关键字
- `exclusiveMinimum` / `exclusiveMaximum` 的数值约束未纳入收紧判定
- `readOnly` / `writeOnly` 字段未按方向过滤（会按普通字段比较）
- 不解析外部 `$ref` 文件或 URL（离线安全考虑）
- 响应中"字段语义变化"（如 `time` 从秒改成毫秒）不在结构规则覆盖范围，需要人工评审配合

## 与客户端（Swift / Android）联动建议

- 响应字段删除/类型变化：同步更新 `Codable`/`data class` 模型，旧版本客户端先加可选属性做兼容；
- 响应枚举新增值：客户端枚举使用 `String` 原生值 + 未知值 fallback（如 `case unknown(String)`）；
- 必填参数/字段新增：确认客户端发布顺序，通常先发布客户端（带默认值/新字段），后端再强制校验；
- 约束收紧：先在测试环境跑一遍旧版本客户端的真实流量，确认不会触发 400。
