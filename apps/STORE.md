# 스토어 등록 준비물 (2026-12-24 기준)

비용·계정 만들기·약관 동의·제출은 운영자(Kim)가 직접 합니다. 아래 금액과 규칙은 각 스토어 공식 페이지에서 2026-12-23에 확인했어요.

## 순서 (추천)

1. 서버: 이 PR의 차단 API, 베타 PR(`feat/beta-prep`)의 이용약관·개인정보처리방침 페이지를 운영에 올립니다.
   스토어는 개인정보처리방침 URL과 공개 연락처를 요구합니다.
2. Google Play 개발자 계정(1회 $25) → 비공개 테스트 시작. **새 개인 계정은 테스터 12명 이상이 14일 연속 참여**해야 정식 출시를 신청할 수 있어서, 가장 먼저 시작하는 게 좋아요. 클로즈드 베타 참가자를 그대로 테스터로 모시면 됩니다.
3. Apple Developer Program(연 $99) → TestFlight 베타 → App Store 심사.
4. 두 스토어 정식 출시.

## Google Play

- [ ] 개발자 계정 등록: $25 1회. 본인 명의 신분증·카드 확인, Play Console 앱으로 안드로이드 기기 인증.
- [ ] 업로드 키 만들기 (android/README.md), Play App Signing 사용.
- [ ] 앱 만들기: 패키지 이름 `app.salstar.android`, 앱 이름 "살별".
- [ ] 비공개 테스트 트랙에 AAB 올리고 테스터 12명 이상 초대 → 14일 연속 유지 → 프로덕션 신청.
- [ ] 스토어 등록정보: 짧은 설명(80자), 자세한 설명, 아이콘 512×512(`store/play-icon-512.png`는 임시), 대표 그래픽 1024×500, 휴대폰 스크린샷 2장 이상.
- [ ] 데이터 보안 양식: 사용자가 쓴 글(별)과 기기별 익명 ID를 서비스 제공에만 쓰고, 광고·추적 없음, 전송 중 암호화(HTTPS). AI 태깅을 켜면 글이 OpenAI로 보내진다고 적어야 해요.
- [ ] 콘텐츠 등급 설문: 사용자가 글을 올리고 서로 볼 수 있음, 신고·글 숨기기 있음.
- [ ] 개인정보처리방침 URL: https://salstar.app/privacy
- [ ] 앱 링크: assetlinks.json 배포 (android/README.md).

## App Store

- [ ] Apple Developer Program 가입: 연 $99. 개인으로 가입하면 스토어에 본인 이름이 판매자로 나와요 (조직은 D-U-N-S 번호 필요).
- [ ] App Store Connect에서 앱 만들기: 번들 ID `app.salstar.ios`, 이름 "살별".
- [ ] `project.yml`에 팀 ID 넣기, Associated Domains 켜기, apple-app-site-association 배포 (ios/README.md).
- [ ] 앱 개인정보 라벨: 사용자 콘텐츠, 기기 ID(익명 토큰) — 사용자와 연결 안 됨, 추적 없음. `PrivacyInfo.xcprivacy`와 맞춥니다.
- [ ] 연령 등급 설문: 사용자 생성 콘텐츠가 있어 높은 등급이 나올 수 있어요.
- [ ] 스크린샷: 6.9인치 아이폰(필수), 아이패드를 지원하면 13인치 아이패드.
- [ ] 심사 메모: 가입 없이 쓰는 앱이라고 적고, 초대 코드가 켜져 있으면 심사용 코드를 적어 줍니다.

## 두 스토어의 사용자 콘텐츠 규칙과 앱의 대응

| 요구 | 앱에서 |
|---|---|
| 올리기 전에 이용약관·운영정책 동의 (Google) | 처음 별을 띄울 때 동의 창 |
| 부적절한 내용 거르기 (Apple 1.2) | 서버 모더레이션: 개인정보·금칙어 검사, 관리자 금칙어 관리 |
| 신고와 빠른 처리 (둘 다) | 별마다 "신고하기", 신고가 쌓이면 가려짐, 관리자 "별 지우기" |
| 글·사용자 차단 (둘 다) | "이 글 안 보기": 고른 글을 목록·랭킹·실시간에서 뺌. 관리자 "쓰기 멈춤": 약관을 어긴 사람이 새 글을 못 쓰게 함. Google은 앱 안에서 이용자가 사람을 차단하는 기능을 요구하므로, 심사에서 보완 요청을 받을 수 있음 |
| 공개 연락처 (Apple) | 설정 > 문의하기 (salstar.admin@gmail.com) |
| 익명·랜덤 채팅 위주 앱은 내릴 수 있음 (Apple 1.2) | 살별은 1:1 대화가 없는 짧은 글 게시판이라는 점을 심사 메모에 설명 |
| 웹을 감싼 것 이상의 기능 (Apple 4.2) | 네이티브 우주 화면, 실시간 갱신, 공유 시트, 키체인 저장 |

## 참고한 공식 문서

- Apple Developer Program: https://developer.apple.com/kr/programs/
- App Review Guidelines (1.2, 4.2, 5.1.1): https://developer.apple.com/app-store/review/guidelines/
- Google Play 개발자 계정 등록: https://support.google.com/googleplay/android-developer/answer/6112435
- 새 개인 계정의 테스트 요건: https://support.google.com/googleplay/android-developer/answer/14151465
- Google Play 사용자 제작 콘텐츠 정책: https://support.google.com/googleplay/android-developer/answer/9876937
