# 错误目录：典型日志特征、排查命令与修复路径

> 配合 `scripts/analyze_build_log.py` 输出的分类使用。报告里的类别名对应下面 `id`。

## 1. compile_error（编译错误）

**日志特征**

```
/Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift:24:23: error: cannot find 'DoorCommand' in scope
```

**排查顺序**

1. 打开首个报错的文件和行号，看报错符号的拼写、作用域（`private`/`internal`）、是否缺少 `import`
2. 检查同文件其它错误：Swift 的后续错误常由第一个错误级联产生
3. 若一个文件有大量「value of type X has no member Y」，先查 X 的定义是否变了
4. 清理后重跑：`xcodebuild clean build` 或删除 DerivedData

**常用命令**

```bash
xcodebuild -workspace App.xcworkspace -scheme App -destination 'generic/platform=iOS Simulator' build 2>&1 | tee build.log
```

## 2. missing_module（No such module）

**日志特征**

```
Foo.swift:3:8: error: no such module 'DemoCrypto'
```

**排查**

- 拼写：模块名与 target / 包名一致，区分大小写
- 该 target 是否依赖了对应模块（SPM target dependencies、Podfile、Link Binary With Libraries）
- 自定义 modulemap / Framework Search Paths 是否包含路径
- SPM 依赖是否已经 resolve（`xcodebuild -resolvePackageDependencies`）

## 3. linker_undefined_symbol（Undefined symbols）

**日志特征**

```
Undefined symbols for architecture arm64:
  "_OBJC_CLASS_$_DemoSDKClient", referenced from:
      objc-class-ref in DoorService.o
ld: symbol(s) not found for architecture arm64
```

**排查**

| 符号样式 | 常见原因 | 处理 |
|----------|----------|------|
| `_OBJC_CLASS_$_X` | Objective-C 类静态库未加 `-ObjC` | Other Linker Flags 加 `-ObjC`（必要时 `-all_load`） |
| `_XxxSymbol`（C/C++） | 源文件未加入 target、未 `extern "C"`、`.c` 被当成 `.cpp` | 检查 Compile Sources、`extern "C"`、文件后缀 `.mm`/`.m` |
| Swift mangled `_$s...` | Swift 文件未加入 target 或 module 未链接 | 检查 Target Membership 与依赖 |
| 某个第三方库 | 只链接了头文件没有链接库 / 版本不匹配 | 确认 Link Binary、Embed、Search Paths |

## 4. linker_framework（framework / library not found）

```
ld: framework not found DemoSDK
ld: library not found for -lDemoCrypto
```

- framework：Link Binary With Libraries + Embed & Sign；Framework Search Paths 指向 `.framework` 所在目录
- library：`-lFoo` 对应 `libFoo.a` / `libFoo.tbd`，检查 Library Search Paths 与路径大小写
- 真机/模拟器产物混用：确认引入的 framework 包含当前架构

## 5. linker_duplicate_symbol（duplicate symbol）

```
duplicate symbol '_DemoUtil' in:
    /.../Build/Intermediates.noindex/DemoCarApp.build/.../A.o
    /.../Build/Intermediates.noindex/DemoCarApp.build/.../B.o
```

- 同一 `.m/.swift` 文件被两个 target 或静态库同时编译
- 第三方库被 Pods 和 SPM 同时引入
- 头文件里定义了非 `static`/`inline` 的全局变量或函数

## 6. signing（签名与证书）

**日志特征**

```
error: Signing for "DemoCarApp" requires a development team. Select a development team in the Signing & Capabilities editor.
error: No profiles for 'com.example.democarapp' were found
error: Provisioning profile "DemoDev" doesn't include signing certificate "..."
```

**排查**

```bash
security find-identity -v -p codesigning          # 本机可用证书
ls ~/Library/MobileDevice/Provisioning\ Profiles/  # 本机描述文件
xcodebuild -showBuildSettings -scheme DemoCarApp | grep -E "DEVELOPMENT_TEAM|PROVISIONING_PROFILE|CODE_SIGN"
```

- Xcode：Signing & Capabilities 勾选 Automatically manage signing 并选 Team
- CI：检查 `DEVELOPMENT_TEAM`、`PROVISIONING_PROFILE_SPECIFIER`、`CODE_SIGN_IDENTITY`；确认 keychain 已解锁且证书导入正确
- Bundle ID 与描述文件 App ID 必须匹配（通配符/显式）

## 7. dependency（SPM / CocoaPods 依赖解析）

**日志特征**

```
error: Could not resolve package dependencies:
  Dependencies could not be resolved because no versions of 'DemoKit' match the requirement
```

- `xcodebuild -resolvePackageDependencies -workspace App.xcworkspace -scheme App` 看具体哪个包
- Xcode：File → Packages → Reset Package Caches / Update to Latest Package Versions
- 检查 tag/分支是否存在、私有仓库权限与 SSH key、网络代理、`Package.resolved` 冲突
- CocoaPods：`pod install --repo-update`，检查 Podfile 版本约束与本地 pod 路径

## 8. destination（运行目标 / 模拟器）

```
xcodebuild: error: Unable to find a destination matching the provided destination specifier
```

```bash
xcrun simctl list devices available
xcrun simctl list runtimes
xcodebuild -showdestinations -scheme DemoCarApp
```

- 设备名/OS 版本写错；运行中的模拟器需要 `platform=iOS Simulator,id=<UDID>`
- 缺少对应 iOS Simulator runtime：Xcode → Settings → Components 安装

## 9. architecture（架构不匹配）

```
ld: building for iOS Simulator, but linking in object file built for iOS, file '.../DemoSDK.framework/DemoSDK' for architecture arm64
```

```bash
lipo -info DemoSDK.framework/DemoSDK
file DemoSDK.framework/DemoSDK
```

- 使用 XCFramework 提供真机 + 模拟器 slice；旧的 fat framework 可能缺少 arm64-simulator
- 不要随手在 `EXCLUDED_ARCHS[sdk=iphonesimulator*]` 里排除 arm64（Apple Silicon 机器会直接失败）
- 确认 Build Active Architecture Only 设置是否符合预期

## 10. resource_asset（资源 / 资产目录 / Storyboard）

**日志特征**：`com.apple.actool.errors`、`IBTool`、`The operation couldn't be completed`、`Storyboard` 编译失败

- 用 `xcrun actool Assets.xcassets --compile /tmp/out --platform iphonesimulator --minimum-deployment-target 15.0 --output-format human-readable-text` 单独跑
- 检查 `Contents.json` 是否损坏、图片文件名大小写、同一图片被声明两次、AppIcon 尺寸缺失
- Storyboard/XIB：打开文件看具体 IB 报错行；清理 Xcode DerivedData 后重试

## 11. duplicate_output（Multiple commands produce）

```
error: Multiple commands produce '/.../DemoCarApp.app/Info.plist'
```

- 同一文件被多个 target 或 Build Phase 拷贝到同一位置
- 检查 Copy Bundle Resources、Embed Frameworks、`INFOPLIST_FILE` 与 `GENERATE_INFOPLIST_FILE` 是否同时生效
- 删除重复引用的资源或脚本输出

## 12. missing_input（Build input file cannot be found）

- 文件被移动/删除、文件名大小写不一致（APFS 默认不区分，但 CI Linux/git 区分）
- git submodule / Git LFS 未拉取
- `.xcodeproj` 中残留已删除文件的引用：移除再重新添加

## 13. build_phase（Run Script / PhaseScriptExecution）

- 在 Xcode 报告导航器里展开对应 Run Script 的完整输出
- 在终端单独执行脚本，检查依赖工具（swiftlint、swiftgen、xcodegen 等）是否安装、PATH 是否完整
- 路径包含空格要加引号；脚本里的 `set -e` 会让任一命令失败导致阶段失败
- CI 上检查脚本执行权限 `chmod +x`

## 14. compiler_crash（编译器崩溃）

**日志特征**：`Please submit a bug report`、`Stack dump`、`While evaluating request ...`

- 记录触发文件与代码位置（常为大表达式、复杂类型推断、宏展开）
- 清理 DerivedData，关闭增量编译重试
- 拆分表达式、显式声明类型、减少单文件行数
- 仍复现：搜索 Xcode / Swift 版本对应已知 issue，附最小复现工程反馈

## 15. environment（磁盘 / 权限）

- `No space left on device`：清理 `~/Library/Developer/Xcode/DerivedData`、旧模拟器 `xcrun simctl delete unavailable`
- `Permission denied`：检查目录属主与 CI 工作目录可写
- 确认磁盘剩余空间 > 10GB

## 16. test_failure（测试失败）

- 报告里会列出失败用例名与耗时
- 看 `xcresult`：`xcrun xcresulttool get test-results tests --path Test.xcresult`
- 区分代码回归、测试数据/环境依赖（网络、时区、语言环境、模拟器状态）

---

## 附：脚本不能自动归类时

如果报告显示 `other_error` 或未识别到，建议：

1. 确认日志完整（包含 `** BUILD FAILED **` / `** BUILD SUCCEEDED **`）
2. 用 `-verbose` 或 Xcode 完整日志重新收集
3. 把日志里**最早出现的** `error:` 前后 30 行提供给 AI 做人工分析
