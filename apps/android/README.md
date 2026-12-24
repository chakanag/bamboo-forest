# SalStar 안드로이드 앱

- `core/`: 플랫폼과 무관한 로직 (API 클라이언트, 익명 토큰·초대 코드, 별 수명·자리, 실시간 스트림). JVM만 있으면 테스트됩니다.
- `app/`: Jetpack Compose 화면 (우주, 별 상세, 쓰기, 설정).

## 빌드

```bash
./gradlew :core:test                 # 공통 로직 테스트
./gradlew :app:assembleDebug         # 디버그 APK (app/build/outputs/apk/debug)
./gradlew :app:installDebug          # 연결된 기기·에뮬레이터에 설치
./gradlew :app:assembleDebug -PsalstarApi=http://10.0.2.2:8000   # 에뮬레이터에서 로컬 서버 쓰기
```

안드로이드 SDK가 없는 곳에서는 `SALSTAR_CORE_ONLY=1 ./gradlew :core:test`로 공통 로직만 시험합니다.

## 출시용 빌드 (Google Play)

업로드 키는 저장소에 넣지 않습니다. 한 번 만들어 안전한 곳에 보관하세요 (잃어버리면 Play Console에서 재설정 요청이 필요해요).

```bash
keytool -genkeypair -v -keystore ~/salstar-upload.jks -alias upload -keyalg RSA -keysize 4096 -validity 10000
export SALSTAR_UPLOAD_KEYSTORE=~/salstar-upload.jks
export SALSTAR_UPLOAD_KEYSTORE_PASSWORD=...  SALSTAR_UPLOAD_KEY_ALIAS=upload  SALSTAR_UPLOAD_KEY_PASSWORD=...
./gradlew :app:bundleRelease          # app/build/outputs/bundle/release/app-release.aab
```

`versionCode`는 올릴 때마다 1씩 늘립니다 (`app/build.gradle.kts`).

## 앱 링크 (공유 링크를 앱에서 바로 열기)

Play Console > 앱 무결성 > 앱 서명에서 **앱 서명 키 인증서 SHA-256**을 복사해,
웹에 `web/public/.well-known/assetlinks.json`을 아래처럼 만들어 배포합니다.

```json
[{"relation":["delegate_permission/common.handle_all_urls"],
  "target":{"namespace":"android_app","package_name":"app.salstar.android",
            "sha256_cert_fingerprints":["AB:CD:..."]}}]
```
