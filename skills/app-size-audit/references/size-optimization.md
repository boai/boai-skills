# 包体积优化参考手册

> 配合 `scripts/audit_size.py` 的报告使用。先定位（报告分类 / Top 文件 / 对比），再按本手册逐项评估。

## 一、评估口径

- **脚本口径**：zip 元数据中的未压缩大小（`file_size`），约等于安装后占用；`--budget-mb` 也按此判定。
- **App Store**：App Store Connect → App 大小报告（按设备型号、 thinning 后的实际下载大小）
- **Google Play**：Play Console → App bundle explorer / 设备下载大小
- 两者与本地口径会有差异，预算建议留 5%–10% 余量或以商店后台为准。

## 二、iOS 优化清单

### 1. 主二进制（main_binary）

| 手段 | 做法 | 预期 |
|------|------|------|
| 编译优化 | Release 使用 `-O` / `-Osize`（Swift Optimization Level），开启 Whole Module Optimization | 5%–15% |
| 死代码剥离 | `DEAD_CODE_STRIPPING = YES`（默认开）；检查未使用的静态库 | 1%–5% |
| Swift 泛型特化膨胀 | 对性能不敏感的大泛型函数使用 `@_optimize(size)` 或减少泛型实例化 | 视项目而定 |
| 链接时优化 | LTO（`LLVM_LTO`）谨慎评估构建时间 | 1%–3% |
| 资源/代码分离 | 大字符串表、离线数据改为按需下载 | 视项目而定 |

### 2. 动态框架（frameworks）

- 自己开发的 Swift 模块优先改为**静态库 / 静态 framework**（`MACH_O_TYPE = staticlib`），避免动态库元数据与重复符号
- 检查是否把**调试版** SDK / 模拟器架构打进发布包（`lipo -info`）
- 不常用的重 SDK 延后到首次使用时下载或改用轻量 SDK
- Framework 内的 `Modules/*.swiftmodule`、`.swiftdoc`、`.swiftinterface`、`Headers` 等非运行时文件：发布时可在打包阶段清理（注意部分需要 module 场景除外）
- 确认没有重复嵌入同一个 framework

### 3. Swift 运行时库（swift_runtime）

- `ALWAYS_EMBED_SWIFT_STANDARD_LIBRARIES`：iOS 12.2+ 系统已内置 Swift 运行时，一般无需嵌入（根据最低支持版本确认）
- 如果只为少数几个库需要，评估关闭嵌入后系统运行时是否满足

### 4. 资源目录 / 图片（asset_catalog / images）

- 散落的 PNG/JPG 移入 `Assets.xcassets`，由 actool 生成 `Assets.car`（可做 HEIC 压缩、App Thinning 按设备下发 @2x/@3x）
- 大图：压缩为 HEIC/WebP（iOS 14+ 原生支持 WebP 需第三方库，优先 HEIC 或压缩 JPEG），检查是否误放未压缩原图
- 检查重复图片、未使用的图片（可用 Xcode 的 Unused Image 检查或开源工具辅助，人工确认后再删）
- 视频/音频：按需下载（On-Demand Resources）或流式播放

### 5. 本地化资源（localization）

- `*.lproj` 中所有语言的 `Localizable.strings`、storyboard 都会打进包
- 海外多语言发行时评估 On-Demand Resources 或按语言裁剪构建（多 target / 构建脚本）
- 检查是否把测试语言、废弃语言目录打进了发布包

### 6. 调试符号残留（debug_symbols）

出现以下内容说明发布包混入了不该带的文件：

- `*.swiftmodule`、`*.swiftdoc`、`*.swiftinterface`、`*.swiftsourceinfo`（框架 Modules 目录或 Debug 目录）
- `*.dSYM`
- `*.map`

处理：
- 确认 `DEBUG_INFORMATION_FORMAT = dwarf-with-dsym`（dSYM 生成到构建产物目录，由 CI 归档/上传符号服务器，不进 App）
- 检查 Run Script / Copy Files 是否误把 `Modules`、`Debug` 目录拷进 bundle
- 第三方 SDK 的 `.framework/Modules/*.swiftmodule`：发布阶段可脚本剔除（评估是否依赖运行时反射）

### 7. 元数据与签名 / 其他

- `_CodeSignature`、`embedded.mobileprovision`、`Info.plist` 必须保留，不要动
- 检查是否有测试资源、Mock 数据、本地数据库文件误打进包

## 三、Android 优化清单

### 1. 原生库（native_libs / ABI）

- 优先发布 **Android App Bundle（AAB）**，由 Play 按设备 ABI 下发；国内多渠道可评估按 ABI 拆包
- `abiFilters` 只保留 `arm64-v8a`（确认无 32 位设备要求；部分车机 / 老设备仍需 `armeabi-v7a`，**车联网场景务必先确认车型硬件**）
- 检查重复的 `.so`（多个 SDK 各自打包同一库）可用 `packaging { jniLibs { pickFirsts } }` 或统一依赖版本
- 开启 `android:extractNativeLibs="false"`（默认在较高 AGP 版本开启，使 .so 不压缩、支持 mmap，安装体积与启动速度更好）

### 2. Dex 代码（dex）

- Release 开启 R8/ProGuard 混淆与压缩（`minifyEnabled true`、`shrinkResources true`）
- 移除未使用的依赖、用 `debugImplementation` 隔离调试库
- 多 dex 拆分合理，避免重复类

### 3. 资源（res / assets）

- 开启 `shrinkResources`；移除未使用资源（`lint --check UnusedResources` 人工复核）
- 图片转 WebP / VectorDrawable；检查多套分辨率里是否有冗余的 xxxhdpi 大图
- `resConfigs` 限制语言与密度（若使用 App Bundle 可由商店下发，无需手动限制）
- 大体积离线数据放服务端或动态下发（Play Feature Delivery / 自研热资源）

### 4. 元数据与签名

- `META-INF` 中的旧版签名文件、不必要文件清理（AGP 7+ 默认处理）
- 检查是否带了 `.kotlin_module` 之外的调试信息

## 四、通用流程建议

1. **发版前必跑**：`audit_size.py --budget-mb <N> --fail-over-budget` 进 CI，超预算阻塞或告警
2. **每次发版对比上一版**：`--compare`，把「新增/变大 Top 文件」贴进发版评审
3. **建立预算基线**：按渠道/车型/灰度包分别设置（如主包 120MB、海外包 150MB）
4. **优化优先级**：先做「零风险清理」（调试符号、重复文件、未使用资源），再做「配置调整」（strip、R8、Asset Catalog），最后评估「架构调整」（按需下载、SDK 替换）

## 五、如何核对报告里的数字

```bash
# IPA 实际条目与大小
unzip -l DemoCarApp.ipa | sort -k1 -n -r | head -20

# 查重复文件（按 CRC）
unzip -v DemoCarApp.ipa | awk '{print $7, $8}' | sort | uniq -d -w 8 | head

# 框架架构
lipo -info DemoCarApp.app/Frameworks/*.framework/*

# APK
unzip -l app-release.apk | sort -k1 -n -r | head -20
```

> 所有示例与演示数据均为虚构；不要在外部工具上传公司真实安装包。
