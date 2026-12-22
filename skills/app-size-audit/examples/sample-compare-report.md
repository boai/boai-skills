# App 包体积对比报告

- 新版本：`/tmp/size-demo/DemoCarApp-1.1.ipa`（5.5 MB）
- 旧版本：`/tmp/size-demo/DemoCarApp-1.0.ipa`（4.5 MB）
- 体积变化：**+1.0 MB**（+22.5%）
- 文件数变化：22 → 24（+2）
- 体积预算：5.0 MB → ❌ 超出（当前 5.5 MB，已用 110.5%）

## 结论（先看这里）

- 新版本增大了 **1.0 MB**。
- 增量最大的分类：动态框架 +700.3 KB、图片 +130.0 KB、调试符号（可裁剪） +110.0 KB。
- ❌ 已超出体积预算 539.5 KB，必须瘦身或确认预算。

## 分类体积变化

| 分类 | 旧版本 | 新版本 | 变化 | 占比变化 |
|------|--------|--------|------|----------|
| 动态框架 | 1.6 MB | 2.3 MB | +700.3 KB | +5.8 pp |
| 图片 | 1.1 MB | 1.2 MB | +130.0 KB | -2.0 pp |
| 调试符号（可裁剪） | 210.0 KB | 320.0 KB | +110.0 KB | +1.1 pp |
| 主二进制 | 900.0 KB | 950.0 KB | +50.0 KB | -2.7 pp |
| 资源目录（Assets.car） | 350.0 KB | 380.0 KB | +30.0 KB | -0.9 pp |
| 本地化资源 | 147 B | 20.1 KB | +20.0 KB | +0.4 pp |
| Swift 运行时库 | 420.0 KB | 420.0 KB | 0 B | -1.7 pp |
| 元数据与签名 | 8.3 KB | 8.3 KB | 0 B | -0.0 pp |

## 新增文件 Top 5

| 文件 | 变化 | 体积 | 分类 |
|------|------|------|------|
| `DemoCarApp.app/Frameworks/AdSDK.framework/AdSDK` | +700.0 KB | 700.0 KB | 动态框架 |
| `DemoCarApp.app/promo_banner@3x.png` | +480.0 KB | 480.0 KB | 图片 |
| `DemoCarApp.app/Frameworks/AdSDK.framework/Modules/AdSDK.swiftmodule/arm64-apple-ios.swiftmodule` | +60.0 KB | 60.0 KB | 调试符号（可裁剪） |
| `DemoCarApp.app/Frameworks/AdSDK.framework/Info.plist` | +270 B | 270 B | 动态框架 |

## 变大文件 Top 5

| 文件 | 变化 | 体积 | 分类 |
|------|------|------|------|
| `DemoCarApp.app/bg_home.png` | +280.0 KB | 700.0 KB | 图片 |
| `DemoCarApp.app/Debug/DemoCarApp.swiftmodule` | +50.0 KB | 140.0 KB | 调试符号（可裁剪） |
| `DemoCarApp.app/DemoCarApp` | +50.0 KB | 950.0 KB | 主二进制 |
| `DemoCarApp.app/Assets.car` | +30.0 KB | 380.0 KB | 资源目录（Assets.car） |
| `DemoCarApp.app/ja.lproj/Localizable.strings` | +20.0 KB | 20.0 KB | 本地化资源 |

## 删除文件 Top 5

| 文件 | 变化 | 体积 | 分类 |
|------|------|------|------|
| `DemoCarApp.app/DuplicateCopy/bg_home_copy.png` | -420.0 KB | 420.0 KB | 图片 |
| `DemoCarApp.app/banner.png` | -210.0 KB | 210.0 KB | 图片 |

## 变小文件 Top 5

无。

## 建议

1. 本次增量 Top 来源：`AdSDK`（+700.0 KB）、`promo_banner@3x.png`（+480.0 KB）、`bg_home.png`（+280.0 KB）。确认是否符合预期，必要时优化或延迟加载。
2. 已超预算：优先处理新增/变大的大文件与新增框架，再运行本报告确认回到预算内。
