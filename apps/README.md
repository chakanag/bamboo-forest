# SalStar(살별) 앱

웹(salstar.app)과 같은 API를 쓰는 네이티브 앱입니다. 앱마다 따로 만듭니다.

| 폴더 | 내용 | 확인 방법 |
|---|---|---|
| `android/` | Kotlin + Jetpack Compose (안드로이드 8.0 이상) | `./gradlew :core:test :app:assembleDebug` |
| `ios/` | Swift + SwiftUI (iOS 17 이상) | 맥에서 `swift test`, `xcodegen generate` 후 Xcode |
| `store/` | 스토어 등록용 임시 아이콘 | |
| `STORE.md` | 스토어 등록 준비물과 순서 | |

GitHub Actions의 `Apps` 작업이 PR마다 안드로이드 디버그 APK와 iOS 시뮬레이터 빌드를 만들어 봅니다.

## 두 앱이 똑같이 지키는 규칙

- 서버 계약은 `contracts/openapi.json`입니다. 별 자리·밝기·수명 계산은 `web/src/lib/stars.ts`와 같아서
  같은 별은 웹과 앱에서 같은 자리에 뜹니다 (테스트에 웹에서 뽑은 기대값이 들어 있어요).
- 가입이 없습니다. 기기마다 익명 토큰 하나를 받아 안드로이드는 앱 전용 저장소(백업 제외), iOS는 키체인(이 기기 전용)에 둡니다.
- 클로즈드 베타(`BETA_INVITE_REQUIRED=True`)면 처음 별을 띄우거나 공감할 때 초대 코드를 묻습니다.
- 처음 별을 띄우기 전에 이용약관·운영정책 동의를 받습니다 (스토어 사용자 콘텐츠 정책).
- 별마다 공감·공유·신고·"이 글 안 보기"(숨기기)가 있고, 설정에서 숨긴 글 다시 보기·익명 ID 새로 시작·약관·문의가 있습니다.
- 공유 링크 `https://salstar.app/star/{id}`를 앱에서 엽니다 (아래 "앱 링크" 준비가 끝나야 바로 열려요).

## 아직 앱에 없는 것

- 사람 확인(Turnstile)은 웹 위젯이라 앱에서 못 합니다. 서버에서 켜면 앱의 새 기기는 토큰을 못 받으니,
  앱을 내기 전에는 끄거나 앱용 확인(Play Integrity, App Attest)을 따로 붙여야 해요.
- 푸시 알림, 별자리 전용 화면, 이미지 별은 다음 단계입니다.
