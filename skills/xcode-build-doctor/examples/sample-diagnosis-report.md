# Xcode 构建日志诊断报告

- 日志来源：`01-xcode-build-doctor/examples/sample-build-failure.log`
- 诊断结果：❌ 构建失败
- 日志行数：57 ｜ 去重错误：4（原始 5 行）｜ 警告：4 条（去重 4 条）
- 日志中的状态标记：BUILD FAILED

## 结论（先看这里）

- **首个错误（最可能的根因）**：[编译错误] cannot find 'DoorCommand' in scope（/Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift:24:23）
- 共 4 个去重错误，涉及 3 类问题：编译错误 ×2、链接：未定义符号 ×1、签名与证书 ×1
- 说明：后续错误可能是级联现象，建议**从日志中最早出现的错误开始修**，改完重新构建再看剩余错误。
- 首个错误修复建议：定位到首个报错的文件:行号，先从最早出现的错误改起；后续报错常为级联现象。改完清理 DerivedData 或执行 `xcodebuild clean build` 后重试。

## 错误清单（按首次出现顺序）

### 1. [编译错误] cannot find 'DoorCommand' in scope

- 出现次数：2
- 位置：`/Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift:24:23`
- 修复建议：定位到首个报错的文件:行号，先从最早出现的错误改起；后续报错常为级联现象。改完清理 DerivedData 或执行 `xcodebuild clean build` 后重试。

### 2. [编译错误] value of type 'VehicleSummary' has no member 'batteryLevel'

- 位置：`/Users/demo/DemoCarApp/Sources/Vehicle/VehicleListView.swift:42:13`
- 修复建议：定位到首个报错的文件:行号，先从最早出现的错误改起；后续报错常为级联现象。改完清理 DerivedData 或执行 `xcodebuild clean build` 后重试。

### 3. [链接：未定义符号] 未定义符号（架构 arm64）

- 相关符号/名称：`_OBJC_CLASS_$_DemoSDKClient`、`_DemoSDKVersionString`
- 修复建议：根据符号名定位所属源文件或库：确认源文件已加入当前 target、依赖 framework/库已链接；Objective-C 类符号常需在 Other Linker Flags 加 `-ObjC`；C/C++ 符号检查 `extern "C"` 与 .m/.mm 后缀。

### 4. [签名与证书] Signing for "DemoCarApp" requires a development team. Select a development team in the Signing & Capabilities editor. (in target 'DemoCarApp' from project 'DemoCarApp')

- 修复建议：在 Xcode 的 Signing & Capabilities 中选择正确的 Team；确认 Bundle ID 有对应的 Provisioning Profile 且证书已安装在本机；CI 环境检查 `DEVELOPMENT_TEAM`、`PROVISIONING_PROFILE_SPECIFIER`、`CODE_SIGN_IDENTITY` 参数以及 keychain 解锁状态。

### 高频错误模式

| 次数 | 错误模式 |
|------|----------|
| 2 | cannot find '…' in scope |
| 1 | value of type '…' has no member '…' |
| 1 | 未定义符号（架构 arm64） |
| 1 | Signing for "…" requires a development team. Select a development team in the Signing & Capabilities editor. (in target '…' from project '…') |

## 失败命令清单（级联现象）

以下构建命令以非零状态退出；它们通常是上面错误的后果，不是根因：

- `CompileSwiftSources`
- `SwiftEmitModule normal arm64 Emitting\ module\ for\ DemoCarApp (in target 'DemoCarApp' from project 'DemoCarApp')`
- `SwiftCompile normal arm64 Compiling\ DoorService.swift /Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift (in target 'DemoCarApp' from project 'DemoCarApp')`
- `SwiftCompile normal x86_64 Compiling\ DoorService.swift /Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift (in target 'DemoCarApp' from project 'DemoCarApp')`
- `Ld /Users/demo/Library/Developer/Xcode/DerivedData/DemoCarApp-abc/Build/Products/Debug-iphonesimulator/DemoCarApp.app/DemoCarApp normal (in target 'DemoCarApp' from project 'DemoCarApp')`
- `PhaseScriptExecution Generate\ Build\ Info /Users/demo/DemoCarApp/Scripts/generate_info.sh (in target 'DemoCarApp' from project 'DemoCarApp')`
- `CodeSign /Users/demo/Library/Developer/Xcode/DerivedData/DemoCarApp-abc/Build/Products/Debug-iphonesimulator/DemoCarApp.app (in target 'DemoCarApp' from project 'DemoCarApp')`

## 警告摘要（Top 5）

| 次数 | 文件:行 | 警告内容 |
|------|---------|----------|
| 1 | `/Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift:18:23` | variable 'unlockToken' was never used; consider replacing with '_' or removing it |
| 1 | `/Users/demo/DemoCarApp/Sources/Vehicle/DoorService.swift:31:9` | 'keyWindow' was deprecated in iOS 15.0: Use a UIWindowScene's keyWindow instead |
| 1 | `/Users/demo/DemoCarApp/Sources/Vehicle/VehicleListView.swift:50:17` | unused result of call to 'fetchStatus()' |
| 1 | `-` | Run script build phase 'Generate Build Info' will be run during every build because it does not specify any outputs. |

警告模式 Top 4：`variable '…' was never used; consider replacing with '…' or removing it` ×1；`'…' was deprecated in iOS N: Use a UIWindowScene's keyWindow instead` ×1；`unused result of call to '…'` ×1；`Run script build phase '…' will be run during every build because it does not s…` ×1

## 下一步

1. 打开首个错误对应的文件与行号，按上面建议修复。
2. 只修不改的结构问题优先，不要一次性重写全部报错。
3. 重新构建并再次运行本脚本：`python3 analyze_build_log.py --input build.log`，直到错误数为 0。
4. 更详细的错误分类与排查路径见 `references/error-catalog.md`。
