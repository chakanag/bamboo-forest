# SalStar iOS 앱

- `SalStarCore/`: 플랫폼 공통 로직 (Swift 패키지). 맥에서 `cd SalStarCore && swift test`.
- `SalStar/`: SwiftUI 화면 (우주, 별 상세, 쓰기, 설정).
- `project.yml`: XcodeGen 설정. `.xcodeproj`는 저장소에 두지 않습니다.

## 맥에서 열기

```bash
brew install xcodegen
cd apps/ios
xcodegen generate
open SalStar.xcodeproj
```

시뮬레이터에서 실행은 서명 없이 됩니다. 실제 아이폰에 설치·배포하려면 `project.yml`의 `DEVELOPMENT_TEAM`에
Apple 개발자 팀 ID를 넣고 다시 `xcodegen generate` 하세요.

서버 주소는 `project.yml`의 `SalStarAPIBaseURL`입니다 (기본 https://salstar.app).

## 앱 링크 (공유 링크를 앱에서 바로 열기)

웹에 `web/public/.well-known/apple-app-site-association`(확장자 없음, JSON)을 배포합니다. `TEAMID`는 개발자 팀 ID입니다.

```json
{"applinks":{"details":[{"appIDs":["TEAMID.app.salstar.ios"],"components":[{"/":"/star/*"}]}]}}
```

## 출시 (TestFlight → App Store)

Xcode에서 Product > Archive → Distribute App → App Store Connect. 처음엔 TestFlight로 베타 테스터에게 먼저 돌립니다.
