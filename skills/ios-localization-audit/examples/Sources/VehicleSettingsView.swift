// 虚构示例代码：演示 NSLocalizedString / String(localized:) key 引用检查
import SwiftUI

struct VehicleSettingsView: View {
    let tripCount: Int

    var body: some View {
        VStack(alignment: .leading) {
            Text(NSLocalizedString("settings.title", comment: "Settings page title"))
            Text(NSLocalizedString("trip.count", comment: "Trip count"))
            Text(NSLocalizedString("vehicle.typo.key", comment: "拼写错误示例"))
            Text(String(localized: "home.greeting"))
            Text(String(localized: "string.literal.missing"))
            Text(String(localized: "err.msg", table: "Errors"))
            Text(NSLocalizedString("missing.key", tableName: "Errors", comment: "不存在的表"))
        }
    }
}
