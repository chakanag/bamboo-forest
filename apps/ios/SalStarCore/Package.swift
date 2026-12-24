// swift-tools-version:5.9
// SalStar(살별) iOS 앱의 플랫폼 공통 로직: API 클라이언트, 익명 토큰, 별 수명·자리 계산, 실시간 이벤트.
// 맥에서 `swift test`로 시험합니다.
import PackageDescription

let package = Package(
    name: "SalStarCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "SalStarCore", targets: ["SalStarCore"])],
    targets: [
        .target(name: "SalStarCore"),
        .testTarget(name: "SalStarCoreTests", dependencies: ["SalStarCore"]),
    ]
)
