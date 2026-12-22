# 接口契约变更分析报告

- 旧版本：`04-openapi-breaking-diff/examples/api-v1.json`（Demo Vehicle API（虚构示例） / v1.0.0）
- 新版本：`04-openapi-breaking-diff/examples/api-v2.json`（Demo Vehicle API（虚构示例） / v2.0.0）
- 分析结果：❌ 发现 **11 项破坏性变更**，4 项警告，11 项兼容变更

## 结论（先看这里）

- **endpoint_removed**：1 处（GET /v1/legacy/status）
- **param_added_required**：1 处（GET /v1/vehicles）
- **enum_value_removed**：2 处（GET /v1/vehicles、POST /v1/vehicles/{vehicleId}/command）
- **field_nullable_tightened**：1 处（GET /v1/vehicles/{vehicleId}）
- **field_type_changed**：2 处（GET /v1/vehicles/{vehicleId}、POST /v1/vehicles/{vehicleId}/command）
- **field_became_optional_response**：1 处（GET /v1/vehicles/{vehicleId}）
- **response_field_removed**：2 处（GET /v1/vehicles/{vehicleId}、POST /v1/vehicles/{vehicleId}/command）
- **request_field_added_required**：1 处（POST /v1/vehicles/{vehicleId}/command）

**建议**：破坏性变更需要同步发版或保留兼容期。先与后端确认是否可改为兼容设计；必须升级时，按下方清单逐项更新客户端模型（Swift Codable 等）与接口版本。

## 破坏性变更（必须处理）（11）

### 1. [endpoint_removed] 接口被删除：GET /v1/legacy/status

- 位置：`GET /v1/legacy/status`
- 变更：`存在` → `(已删除)`
- 建议：确认是否为新增大版本；若必须下线，提前通知所有调用方并保留过渡期，客户端移除对应调用代码。

### 2. [param_added_required] 新增必填参数：region(query)

- 位置：`GET /v1/vehicles → params.query.region`
- 变更：`(不存在)` → `region（必填，string）`
- 建议：新增必填参数会让旧客户端请求失败。建议改为可选并给默认值，或升级接口版本；客户端同步补齐参数。

### 3. [enum_value_removed] 枚举值被移除：["sleep"]

- 位置：`GET /v1/vehicles → params.query.status`
- 变更：`["online", "offline", "sleep"]` → `["online", "offline"]`
- 建议：请求枚举值被移除：仍发送旧值的客户端会被拒绝。保留旧值或升级接口版本。

### 4. [field_nullable_tightened] 响应字段变为可空（可能返回 null）

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.batteryLevel`
- 变更：`integer(int32)` → `integer(int32)?`
- 建议：可空性收紧：客户端遇到 null 会解码失败。服务端保证绝不为 null，或客户端改为可选并做好兜底。

### 5. [field_type_changed] 类型由 integer(int64) 变为 string

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.mileage`
- 变更：`integer(int64)` → `string`
- 建议：字段类型变化：Swift Codable / Gson 等模型解码可能失败或丢精度。确认是否升级版本，客户端同步更新模型并做兼容兜底。

### 6. [field_became_optional_response] 响应字段由必填变为可选：plateNumber

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.plateNumber`
- 变更：`必填` → `可选`
- 建议：响应字段由必填变为可选：该字段可能缺失，客户端强解包会失败。确认服务端是否仍保证返回，或客户端改为可选值。

### 7. [response_field_removed] 响应字段被删除：rangeKm

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.rangeKm`
- 变更：`rangeKm: number(double)` → `(已删除)`
- 建议：响应字段被删除：依赖该字段的客户端逻辑会失效，强解包会解码失败。建议保留字段（可标 deprecated）或升级版本，客户端先做兼容再切换。

### 8. [enum_value_removed] 枚举值被移除：["ac_off"]

- 位置：`POST /v1/vehicles/{vehicleId}/command → requestBody(application/json).schema.properties.command`
- 变更：`["lock", "unlock", "ac_on", "ac_off"]` → `["lock", "unlock", "ac_on", "horn"]`
- 建议：请求枚举值被移除：仍发送旧值的客户端会被拒绝。保留旧值或升级接口版本。

### 9. [request_field_added_required] 请求体新增必填字段：commandId

- 位置：`POST /v1/vehicles/{vehicleId}/command → requestBody(application/json).schema.properties.commandId`
- 变更：`(不存在)` → `commandId: string（必填）`
- 建议：请求体新增必填字段：旧客户端不传会失败；改为可选并给默认值，或升级接口版本。

### 10. [field_type_changed] 类型由 number(double) 变为 integer

- 位置：`POST /v1/vehicles/{vehicleId}/command → requestBody(application/json).schema.properties.temperature`
- 变更：`number(double)` → `integer`
- 建议：字段类型变化：Swift Codable / Gson 等模型解码可能失败或丢精度。确认是否升级版本，客户端同步更新模型并做兼容兜底。

### 11. [response_field_removed] 响应字段被删除：estimatedSeconds

- 位置：`POST /v1/vehicles/{vehicleId}/command → response[200].schema.properties.estimatedSeconds`
- 变更：`estimatedSeconds: integer` → `(已删除)`
- 建议：响应字段被删除：依赖该字段的客户端逻辑会失效，强解包会解码失败。建议保留字段（可标 deprecated）或升级版本，客户端先做兼容再切换。

## 警告（需人工确认）（4）

### 1. [constraint_tightened] 约束收紧：maximum 50 → 20

- 位置：`GET /v1/vehicles → params.query.size`
- 变更：`integer(int32)` → `integer(int32)`
- 建议：参数/请求约束收紧：旧客户端可能发送超出新范围的值而被拒绝，放宽约束或评估调用方数据分布。

### 2. [enum_value_added_response] 响应枚举新增值：["error"]

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.status`
- 变更：`["online", "offline", "driving", "charging"]` → `["online", "offline", "driving", "charging", "error"]`
- 建议：响应枚举新增值：旧客户端若使用严格枚举会解码失败。客户端枚举增加未知值兜底（如 String 原始值 + default 分支）。

### 3. [response_removed] 响应状态码 404 被移除

- 位置：`GET /v1/vehicles/{vehicleId} → response[404]`
- 变更：`object` → `(已删除)`
- 建议：响应状态码被移除：确认旧客户端是否仍依赖该分支，再决定是否下线。

### 4. [request_field_removed] 请求字段被移除：remember

- 位置：`POST /v1/auth/login → requestBody(application/json).schema.properties.remember`
- 变更：`remember: boolean` → `(已删除)`
- 建议：服务端不再声明该请求字段：若校验严格可能拒绝旧客户端；确认兼容性并通知客户端。

## 兼容变更（无需改造）（11）

### 1. [endpoint_deprecated] 接口被标记为 deprecated

- 位置：`GET /v1/trips`
- 变更：`正常` → `deprecated`
- 建议：接口被标记为 deprecated：评估替代接口并安排迁移时间表。

### 2. [param_added_optional] 新增可选参数：pageSize(query)

- 位置：`GET /v1/trips → params.query.pageSize`
- 变更：`(不存在)` → `integer`
- 建议：新增可选参数，兼容变更。

### 3. [enum_value_added] 枚举新增值：["duration"]

- 位置：`GET /v1/trips → params.query.sort`
- 变更：`["asc", "desc"]` → `["asc", "desc", "duration"]`
- 建议：请求枚举新增值：兼容变更。

### 4. [response_field_added] 响应新增字段：energyKwh

- 位置：`GET /v1/trips → response[200].schema.items.properties.energyKwh`
- 变更：`(不存在)` → `energyKwh: number`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 5. [response_field_added] 响应新增字段：avatarUrl

- 位置：`GET /v1/vehicles → response[200].schema.properties.data.properties.items.items.properties.owner.properties.avatarUrl`
- 变更：`(不存在)` → `avatarUrl: string`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 6. [response_field_added] 响应新增字段：serverTime

- 位置：`GET /v1/vehicles → response[200].schema.properties.serverTime`
- 变更：`(不存在)` → `serverTime: string(date-time)`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 7. [response_field_added] 响应新增字段：online

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.online`
- 变更：`(不存在)` → `online: boolean`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 8. [response_field_added] 响应新增字段：avatarUrl

- 位置：`GET /v1/vehicles/{vehicleId} → response[200].schema.properties.data.properties.owner.properties.avatarUrl`
- 变更：`(不存在)` → `avatarUrl: string`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 9. [endpoint_added] 新增接口：GET /v1/vehicles/{vehicleId}/trips

- 位置：`GET /v1/vehicles/{vehicleId}/trips`
- 变更：`(不存在)` → `存在`
- 建议：新增接口，兼容变更；客户端可按需接入。

### 10. [response_field_added] 响应新增字段：refreshToken

- 位置：`POST /v1/auth/login → response[200].schema.properties.refreshToken`
- 变更：`(不存在)` → `refreshToken: string`
- 建议：响应新增字段：旧客户端通常忽略未知字段，兼容变更。

### 11. [enum_value_added] 枚举新增值：["horn"]

- 位置：`POST /v1/vehicles/{vehicleId}/command → requestBody(application/json).schema.properties.command`
- 变更：`["lock", "unlock", "ac_on", "ac_off"]` → `["lock", "unlock", "ac_on", "horn"]`
- 建议：请求枚举新增值：兼容变更。

## 按接口汇总

| 接口 | 破坏性 | 警告 | 兼容 |
|------|--------|------|------|
| `GET /v1/vehicles/{vehicleId}` | 4 | 2 | 2 |
| `POST /v1/vehicles/{vehicleId}/command` | 4 | 0 | 1 |
| `GET /v1/vehicles` | 2 | 1 | 2 |
| `GET /v1/legacy/status` | 1 | 0 | 0 |
| `POST /v1/auth/login` | 0 | 1 | 1 |
| `GET /v1/trips` | 0 | 0 | 4 |
| `GET /v1/vehicles/{vehicleId}/trips` | 0 | 0 | 1 |

## 使用说明

- 规则口径与判定依据见 `references/breaking-change-rules.md`
- CI 接入：加 `--fail-on-breaking`，发现破坏性变更时退出码为 2，可阻塞合并
- 本报告只基于 OpenAPI 结构对比，不包含示例值/描述文案变化；`structure only` 避免误报
