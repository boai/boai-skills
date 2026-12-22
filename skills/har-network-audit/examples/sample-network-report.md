# HAR 网络请求体检报告

- 输入：`03-har-network-audit/examples/sample-api.har`
- 请求数：**14** ｜ 响应体合计：**1.4 MB** ｜ 域名数：2 ｜ 抓包时间跨度：25.15 s
- 状态分布：2xx 12、5xx 1、无响应 1
- 阈值：慢请求 ≥ 1000 ms ｜ 大响应 ≥ 512 KB ｜ 重复请求窗口 ≤ 5000 ms

## 体检结论（按优先级）

- **[P0] 存在明文 HTTP 请求**：1 个请求走 http://（涉及域名：api.example.com）。抓包可以被中间人读取/篡改，请确认是否全部切换 HTTPS 或 ATS 已拦截。
- **[P0] 敏感信息出现在 URL 查询参数**：1 个请求携带敏感查询参数（token）。URL 会进入访问日志、代理日志和崩溃报告，令牌/手机号/VIN 应放到请求体或 Header，并确认已经 HTTPS。
- **[P0] 响应体中出现疑似个人信息**：共命中 4 处（手机号、疑似 VIN、身份证号、邮箱），报告仅计数不展示内容。确认接口是否返回了超出业务需要的字段，能否脱敏/裁剪。
- **[P1] 请求体包含敏感字段（仅统计字段名，值已忽略）**：字段：password。登录等场景常见；分享 HAR 文件前务必脱敏或使用本报告代替。
- **[P1] 存在服务端错误 / 无响应请求**：2 个请求返回 5xx 或无响应，优先排查。
- **[P1] 存在慢请求**：4 个请求耗时 ≥ 1000 ms，最慢 https://api.example.com/v1/vehicles/<redacted>/status（3200 ms）。
- **[P1] 存在重复请求**：2 组重复调用（其中 1 组发生在 5000 ms 内），可能重复拉取同一数据；结合业务判断是否合并、缓存或防抖。
- **[P1] 大响应未启用压缩**：1 个 ≥50KB 的文本/JSON 响应没有 Content-Encoding，建议服务端开启 gzip/br。
- **[P2] 请求/响应头包含鉴权或会话字段（值已忽略）**：字段：authorization、set-cookie、x-debug-token。HTTPS 下属于正常用法；请确认 HAR 原文件不随意外传，CI 日志里不要打印这些头。
- **[P2] 存在大响应体**：1 个响应 ≥ 512 KB，最大 https://api.example.com/v1/trips/history?page=1（900.0 KB）。考虑分页、字段裁剪或按需加载。
- **[P2] 静态资源缓存策略缺失或禁用**：无 Cache-Control/校验头的静态资源 2 个；明确 no-store/no-cache 的 0 个。

> 隐私说明：本报告已对 URL 中敏感参数、疑似 Token/手机号/VIN 的路径段做脱敏；不包含请求头/响应头的值（仅缓存分析展示 Cache-Control 指令），也不包含请求体/响应体原文。

## 1. 错误请求（共 2）

| 状态 | 方法 | 地址 | 耗时 | 响应体 | 说明 |
|------|------|------|------|--------|------|
| 500 | GET | `https://api.example.com/v1/remote/command` | 2.10 s | 300 B | 服务端错误 |
| 无响应 | GET | `https://api.example.com/v1/coupons` | 2.50 s | 0 B | net::ERR_CONNECTION_TIMED_OUT url=https://api.example.com/v1/verify/***?vin=*** |

## 2. 慢请求 Top 8（≥ 1000 ms 共 4 个）

| 耗时 | TTFB | 方法 | 地址 | 状态 | 响应体 | 标记 |
|------|------|------|------|------|--------|------|
| 3.20 s | 2.80 s | GET | `https://api.example.com/v1/vehicles/<redacted>/status` | 200 | 2.0 KB | ⚠️ 慢 |
| 2.50 s | - | GET | `https://api.example.com/v1/coupons` | 0 | 0 B | ⚠️ 慢 |
| 2.10 s | 1.50 s | GET | `https://api.example.com/v1/remote/command` | 500 | 300 B | ⚠️ 慢 |
| 1.50 s | 400 ms | GET | `https://api.example.com/v1/trips/history?page=1` | 200 | 900.0 KB | ⚠️ 慢 |
| 600 ms | 300 ms | POST | `https://api.example.com/v1/auth/login?token=***` | 200 | 512 B |  |
| 420 ms | 180 ms | GET | `https://api.example.com/v1/vehicles?page=1&size=20` | 200 | 12.5 KB |  |
| 390 ms | 170 ms | GET | `https://api.example.com/v1/vehicles?page=1&size=20` | 200 | 12.5 KB |  |
| 380 ms | 160 ms | GET | `https://api.example.com/v1/vehicles?page=1&size=20` | 200 | 11.8 KB |  |

TTFB（服务端首字节等待）最高：

| TTFB | 总耗时 | 方法 | 地址 |
|------|--------|------|------|
| 2.80 s | 3.20 s | GET | `https://api.example.com/v1/vehicles/<redacted>/status` |
| 1.50 s | 2.10 s | GET | `https://api.example.com/v1/remote/command` |
| 400 ms | 1.50 s | GET | `https://api.example.com/v1/trips/history?page=1` |
| 300 ms | 600 ms | POST | `https://api.example.com/v1/auth/login?token=***` |
| 180 ms | 420 ms | GET | `https://api.example.com/v1/vehicles?page=1&size=20` |

## 3. 重复请求（共 2 组）

| 次数 | 最小间隔 | 方法 | 地址 | 累计耗时 | 累计响应体 | 短时突发 |
|------|----------|------|------|----------|------------|----------|
| 3 | 1.50 s | GET | `https://api.example.com/v1/vehicles?page=1&size=20` | 1.19 s | 36.8 KB | 是 |
| 2 | 24.80 s | GET | `https://cdn.example.com/static/app.js` | 330 ms | 480.0 KB | 否 |

## 4. 大响应与压缩（≥ 512 KB 共 1 个）

| 响应体 | 压缩 | 方法 | 地址 | 状态 | 类型 |
|--------|------|------|------|------|------|
| 900.0 KB | **否** | GET | `https://api.example.com/v1/trips/history?page=1` | 200 | application/json |

未启用压缩的大文本/JSON 响应：

- `https://api.example.com/v1/trips/history?page=1`（900.0 KB，application/json）

## 5. 静态资源缓存（缺少缓存策略 2 个，禁用缓存 0 个）

缺少 Cache-Control / ETag / Expires / Last-Modified：

| 资源 | 大小 | 状态 |
|------|------|------|
| `https://cdn.example.com/static/app.js` | 240.0 KB | 200 |
| `https://cdn.example.com/static/app.js` | 240.0 KB | 200 |

## 6. 明文 HTTP 请求（共 1 个，其中非本机 1 个）

- 涉及域名：api.example.com
- `http://api.example.com/v1/notice`（GET）

## 7. 隐私与安全观察（所有值均已脱敏/忽略）

### 7.1 敏感查询参数

| 接口（不含查询串） | 参数名 | 请求数 |
|--------------------|--------|--------|
| `https://api.example.com/v1/auth/login` | `token` | 1 |

### 7.2 敏感请求/响应头（只列名称与次数，不读取值）

| 位置 | 头名称 | 出现次数 |
|------|--------|----------|
| 请求 | `authorization` | 1 |
| 请求 | `x-debug-token` | 1 |
| 响应 | `set-cookie` | 1 |

### 7.3 请求体敏感字段（只列字段名，不读取值）

| 接口 | 字段路径 | 出现次数 |
|------|----------|----------|
| `https://api.example.com/v1/auth/login` | `password` | 1 |

### 7.4 响应体疑似个人信息（只计数，不展示内容）

| 接口 | 类型 | 命中次数 |
|------|------|----------|
| `https://api.example.com/v1/trips/history` | 手机号 | 1 |
| `https://api.example.com/v1/trips/history` | 邮箱 | 1 |
| `https://api.example.com/v1/trips/history` | 身份证号 | 1 |
| `https://api.example.com/v1/trips/history` | 疑似 VIN | 1 |

- 另有 2 个请求的 URL 路径包含疑似敏感值，已在地址中替换为 `<redacted>`。

## 8. 域名分布 Top 2

| 域名 | 请求数 | 响应体合计 |
|------|--------|------------|
| `api.example.com` | 11 | 943.9 KB |
| `cdn.example.com` | 3 | 520.0 KB |

## 建议清单

1. 把所有非本机 HTTP 请求切到 HTTPS，检查 ATS 配置是否允许了明文。
2. 把 URL 里的 token/手机号/VIN 等挪到请求体或 Header，避免进入访问日志与代理日志。
3. 与后端确认响应字段最小必要原则，对手机号/证件号等做脱敏返回。
4. 对短时间重复的 GET 请求做缓存/合并/防抖；对 POST 确认是否有重复提交风险。
5. 为大体积 JSON 响应开启 gzip/br 压缩，并评估分页或字段裁剪。
6. 为静态资源配置 Cache-Control（带 hash 的文件可长缓存 immutable），并保留 ETag。
7. TTFB 高说明服务端处理慢；耗时高但 TTFB 低说明传输/渲染慢，分别排查。
