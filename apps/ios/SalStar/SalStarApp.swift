import SwiftUI
import SalStarCore

@main
struct SalStarApp: App {
    @State private var model = StarsModel.live()

    var body: some Scene {
        WindowGroup {
            RootView(model: model)
                .preferredColorScheme(.dark)
                // 공유 링크 https://salstar.app/star/{id} 로 열리면 그 별을 띄웁니다 (Associated Domains).
                .onOpenURL { url in
                    if let id = StarLinks.parse(url) { model.openStar(id) }
                }
                .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
                    if let id = StarLinks.parse(activity.webpageURL) { model.openStar(id) }
                }
        }
    }
}
