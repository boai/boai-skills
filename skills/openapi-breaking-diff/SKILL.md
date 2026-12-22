---
name: openapi-breaking-diff
description: 对比两个版本的 OpenAPI 3.x / Swagger 2.0 接口文档，自动识别破坏性变更（接口删除、必填参数/字段新增、字段删除或类型变化、必填性/可空性变化、枚举值移除、响应移除等）、警告与兼容变更，输出带位置、变更前后值和客户端迁移建议的 Markdown 报告与 JSON，支持 --fail-on-breaking 接入 CI。当用户说「接口变了」「后端升级了接口」「OpenAPI 对比」「接口兼容性」「破坏性变更」「Swagger diff」「契约对比」「这次接口改动影响客户端吗」时使用。适用于 App / Web / 后端联调与接口治理。
version: 1.0.0
triggers:
  - 接口对比
  - 破坏性变更
  - OpenAPI diff
  - Swagger 对比
  - 接口兼容性
  - 接口变更影响
  - 契约对比
  - 后端接口升级
---

# 接口契约变更分析

## 解决什么问题

后端发来「接口小改了一下，应该不影响客户端」，结果联调时解码失败：字段被删了、类型从 int 改成了 string、optional 变成了 required、枚举新增了未知值、响应字段可能为 null……这些问题如果等到提测才发现，返工成本已经产生。

这个 Skill 的原则：**兼容性判定由脚本按固定规则确定性完成，AI 负责解释影响范围、评估客户端代码改动点。** 支持 OpenAPI 3.0/3.1 与 Swagger 2.0，JSON 与 YAML，解析 `$ref` / `allOf`、识别递归 schema（不会死循环）、忽略描述文案等非结构变化，不联网。

## 何时使用

- 后端给出新版 OpenAPI / Swagger，想知道对现有客户端是不是破坏性变更
- 发版前做接口契约回归，防止「悄悄改坏的接口」上线
- 后端接口变更评审，需要一份可归档的影响分析报告
- 把契约检查接进 CI：`--fail-on-breaking` 发现破坏性变更直接阻塞合并

**不适用**：只有 JSON 响应样本没有接口文档（可先用 `api-to-swift-model` 思路对比样本字段）；GraphQL / gRPC 协议（本工具只支持 OpenAPI / Swagger）。

## 工作流

### 第 1 步：准备新旧版本文档

- 从后端仓库 / 接口平台导出旧版与新版 OpenAPI（JSON 或 YAML）
- Swagger 2.0 的 `definitions`、`parameters(in: body)`、`responses.schema`、`consumes/produces` 均支持
- YAML 需要 `PyYAML`（`python3 -m pip install --user pyyaml`）；JSON 无需任何第三方库

### 第 2 步：运行对比脚本

```bash
# <skill目录> 换成实际路径；安装后通常是 ~/.claude/skills/openapi-breaking-diff
python3 <skill目录>/scripts/diff_openapi.py \
  --old api-v1.json --new api-v2.json \
  --out contract-diff.md --json-out contract-diff.json
```

CI 卡口（发现破坏性变更退出码 2）：

```bash
python3 <skill目录>/scripts/diff_openapi.py \
  --old api-v1.json --new api-v2.json \
  --fail-on-breaking --out contract-diff.md
```

参数说明：

| 参数 | 说明 |
|------|------|
| `--old` | 旧版本 OpenAPI / Swagger 文件 |
| `--new` | 新版本 OpenAPI / Swagger 文件 |
| `--out` | Markdown 报告输出路径，默认 stdout |
| `--json-out` | 可选：结构化 JSON（CI / 看板用） |
| `--fail-on-breaking` | 存在破坏性变更时退出码为 2（仍会先写出报告） |
| `--force` | 覆盖已存在的输出文件 |

退出码：`0` 完成且无破坏性变更（或未开启 `--fail-on-breaking`）；`1` 输入/解析错误；`2` 有破坏性变更且开启了 `--fail-on-breaking`。

### 第 3 步：读报告

报告结构：

1. **结论（先看这里）**：按规则聚合的破坏性变更统计 + 总体建议
2. **破坏性变更（必须处理）**：每项包含规则 ID、位置（接口 → 参数/请求体/响应字段路径）、变更前后值、建议
3. **警告（需人工确认）**：约束收紧、响应枚举新增值、非 2xx 响应移除、请求字段移除、组合 schema 变化等
4. **兼容变更（无需改造）**：新增接口/可选参数/可选字段、请求枚举新增值、宽松变化等
5. **按接口汇总**：每个接口的 破坏性/警告/兼容 数量

### 第 4 步：AI 评估客户端改动点

脚本告诉你「哪里变了、算不算破坏性」，AI 结合客户端代码把影响落到具体文件：

- **响应字段删除 / 类型变化 / 变为可空**：在 Swift 代码中搜索对应 `Codable` 模型（如 `struct Vehicle`、`let rangeKm`），标出哪个字段会解码失败？是否已在其它地方使用？
- **必填字段新增（请求）**：搜索构造该请求体的代码，是否漏传新字段
- **枚举值变化**：检查客户端是否用严格枚举（`enum Status: String, Codable`）还是 `String`；响应新增值建议加兜底
- **必填/可选变化**：检查解码是否强制解包、是否有默认值
- **接口删除 / 响应码移除**：全局搜索调用路径，列出租约/降级方案
- 给出**发布顺序建议**（通常客户端先兼容 → 后端再切换；或后端兼容期 → 客户端升级 → 后端下线）

规则明细和判定边界见 `references/breaking-change-rules.md`。

### 第 5 步：复验

按建议修改后重新对比：`--fail-on-breaking` 应恢复到退出码 0，或破坏性项均已有明确兼容方案。

## 判定口径速览

| 变更 | 请求方向 | 响应方向 |
|------|----------|----------|
| 字段删除 | 警告 | **破坏性** |
| 新增必填字段 | **破坏性** | 兼容（旧客户端忽略未知字段） |
| 字段 可选→必填 | **破坏性** | 兼容 |
| 字段 必填→可选 | 兼容 | **破坏性**（可能缺失） |
| 字段新增 nullable | 兼容 | **破坏性**（null 解码失败） |
| 字段去掉 nullable | **破坏性** | 兼容 |
| 类型 / 格式变化 | **破坏性** / 警告 | **破坏性** / 警告 |
| 枚举移除值 | **破坏性** | 兼容 |
| 枚举新增值 | 兼容 | 警告（严格枚举解析失败） |
| 新增必填参数 | **破坏性** | — |
| 新增可选参数 | 兼容 | — |
| 约束收紧（max/min/pattern） | 警告 | — |
| 接口 / 2xx 响应删除 | **破坏性** | — |
| 非 2xx 响应删除 | 警告 | — |
| 响应 `content` / 某 media type schema 整体移除 | — | **破坏性**（2xx） |
| 新增并列 media type（旧类型保留） | 兼容 | 兼容 |
| `const` 约束变更 | **破坏性** | **破坏性** |
| 仅 `required` 集合变化（无 properties） | 按字段必填规则判定 | 按字段必填规则判定 |

## 无本地环境时（飞书 Aily / 纯对话降级模式）

1. 让用户粘贴新旧两版 OpenAPI 的相关片段（paths + components.schemas）
2. 按上表口径人工逐项对比；明确说明 **这是降级模式，未经过脚本解析 `$ref`/`allOf` 与完整字段遍历**
3. 优先检查：接口是否删除、必填参数是否新增、响应字段是否删改、类型与可空性是否变化
4. 建议回到本地运行脚本获得完整报告

## 验证方式

```bash
# <skill目录> 换成实际路径
python3 <skill目录>/scripts/diff_openapi.py \
  --old <skill目录>/examples/api-v1.json \
  --new <skill目录>/examples/api-v2.json \
  --out /tmp/diff.md --json-out /tmp/diff.json --fail-on-breaking
# 预期退出码 2：11 项破坏性、4 项警告、11 项兼容变更

# 完全相同版本应无变更
python3 <skill目录>/scripts/diff_openapi.py \
  --old <skill目录>/examples/api-v1.json \
  --new <skill目录>/examples/api-v1.json
```

## 常见错误

| 错误 | 正确做法 |
|------|----------|
| 只看 `git diff` 的文本差异 | 运行本脚本按语义判断，文本重排/描述修改不会误报 |
| 认为响应新增字段一定兼容 | 对旧的强类型模型一般兼容，但新增**枚举值**可能让严格枚举解码失败（脚本标警告） |
| 认为响应删除字段无所谓 | 客户端强解包会直接解码失败，属于破坏性变更 |
| 把描述文案修改当接口变更 | 脚本只比较结构，忽略 description/summary/example |
| 破坏性变更不评估发布顺序 | 给出「客户端先兼容 → 后端切换」或「后端保留兼容期」的方案 |
| 用脚本替代人工评审 | 脚本给出规则判定与位置，业务语义（如字段含义变化）仍需人工确认 |
| `$ref` 指向外部地址 | 脚本只解析文档内 `#/...` 本地引用；外部引用会标 `schema_unresolved` 警告 |
