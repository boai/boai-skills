# App 包体积体检报告

- 输入：`/tmp/size-demo/DemoCarApp-1.0.ipa`
- 平台 / 应用：iOS（IPA / App） ｜ `DemoCarApp.app`
- 解压后总体积：**4.5 MB**（22 个文件） ｜ 压缩包体积：4.5 MB
- 体积预算：8.0 MB（基准：解压后体积（近似安装体积））→ ✅ 预算内

## 体检结论

- ℹ️ **体积在预算内**：当前 4.5 MB / 预算 8.0 MB，已用 56.4%，剩余 3.5 MB。
- ⚠️ **发现调试符号文件**：2 个调试符号文件（210.0 KB），发布包不应包含，可在打包阶段剥离 / 关闭 `DEBUG_INFORMATION_FORMAT` 或清理 Modules 目录。
- ⚠️ **存在内容完全相同的文件**：1 组重复文件，多占 420.0 KB（约 9.1%）。
- ℹ️ **存在较大的图片资源**：3 张图片大于 200KB，共 1.0 MB；可转为 HEIC/WebP、适当降分辨率或放入 Asset Catalog 使用压缩。
- ℹ️ **说明**：Bundle ID：com.example.democarapp

## 体积构成

| 分类 | 体积 | 占比 | 文件数 | 分布 |
|------|------|------|--------|------|
| 动态框架 | 1.6 MB | 35.5% | 6 | `████░░░░░░` |
| 图片 | 1.1 MB | 23.6% | 4 | `██░░░░░░░░` |
| 主二进制 | 900.0 KB | 19.5% | 1 | `██░░░░░░░░` |
| Swift 运行时库 | 420.0 KB | 9.1% | 2 | `█░░░░░░░░░` |
| 资源目录（Assets.car） | 350.0 KB | 7.6% | 1 | `█░░░░░░░░░` |
| 调试符号（可裁剪） | 210.0 KB | 4.5% | 2 | `█░░░░░░░░░` |
| 元数据与签名 | 8.3 KB | 0.2% | 3 | `█░░░░░░░░░` |
| 本地化资源 | 147 B | 0.0% | 3 | `░░░░░░░░░░` |

## Top 8 最大文件

| # | 文件 | 体积 | 占比 | 分类 |
|---|------|------|------|------|
| 1 | `DemoCarApp.app/Frameworks/WeChatSDK.framework/WeChatSDK` | 1.2 MB | 26.0% | 动态框架 |
| 2 | `DemoCarApp.app/DemoCarApp` | 900.0 KB | 19.5% | 主二进制 |
| 3 | `DemoCarApp.app/DuplicateCopy/bg_home_copy.png` | 420.0 KB | 9.1% | 图片 |
| 4 | `DemoCarApp.app/bg_home.png` | 420.0 KB | 9.1% | 图片 |
| 5 | `DemoCarApp.app/Assets.car` | 350.0 KB | 7.6% | 资源目录（Assets.car） |
| 6 | `DemoCarApp.app/Frameworks/libswiftCore.dylib` | 300.0 KB | 6.5% | Swift 运行时库 |
| 7 | `DemoCarApp.app/Frameworks/Alamofire.framework/Alamofire` | 260.0 KB | 5.6% | 动态框架 |
| 8 | `DemoCarApp.app/banner.png` | 210.0 KB | 4.5% | 图片 |

## 框架 Top 8

| 框架 | 体积 | 占比 | 文件数 |
|------|------|------|--------|
| `WeChatSDK.framework` | 1.2 MB | 26.0% | 2 |
| `libswiftCore.dylib` | 300.0 KB | 6.5% | 1 |
| `Alamofire.framework` | 260.3 KB | 5.6% | 2 |
| `DemoSDK.framework` | 180.3 KB | 3.9% | 2 |
| `libswift_Concurrency.dylib` | 120.0 KB | 2.6% | 1 |

## 本地化资源 Top 8

| 语言目录 | 体积 | 占比 | 文件数 |
|----------|------|------|--------|
| `zh-Hans` | 93 B | 0.0% | 1 |
| `ja` | 29 B | 0.0% | 1 |
| `en` | 25 B | 0.0% | 1 |

## 调试符号残留（可裁剪，共 210.0 KB）

| 文件 | 体积 |
|------|------|
| `DemoCarApp.app/Frameworks/DemoSDK.framework/Modules/DemoSDK.swiftmodule/arm64-apple-ios.swiftmodule` | 120.0 KB |
| `DemoCarApp.app/Debug/DemoCarApp.swiftmodule` | 90.0 KB |

## 较大图片（≥ 200KB，共 3 张 / 1.0 MB）

| 文件 | 体积 |
|------|------|
| `DemoCarApp.app/bg_home.png` | 420.0 KB |
| `DemoCarApp.app/DuplicateCopy/bg_home_copy.png` | 420.0 KB |
| `DemoCarApp.app/banner.png` | 210.0 KB |

## 重复文件（潜在节省 420.0 KB）

### 1. 2 份相同文件，每份 420.0 KB，浪费 420.0 KB

- `DemoCarApp.app/DuplicateCopy/bg_home_copy.png`
- `DemoCarApp.app/bg_home.png`

合计 1 个冗余文件，节省估算按未压缩体积计算。

## 优化建议

1. 移除调试符号（`.swiftmodule` / `.dSYM` 等）：发布包只需保留符号表在 dSYM 中归档，不需要放入 App。
2. 合并重复文件：优先处理同一资源的多个拷贝（如重复打包的图片、配置文件、SDK 资源）。
3. 压缩大图：使用 Asset Catalog 的 HEIC/压缩选项，去掉未使用的 @2x/@3x，或改用矢量 PDF。
4. 关注大框架：`WeChatSDK.framework` 占比超过 15%，评估静态链接、裁剪未使用架构、去掉调试符号。
