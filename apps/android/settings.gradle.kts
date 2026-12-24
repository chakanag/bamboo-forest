// SalStar(살별) 안드로이드 앱
//
// :core  플랫폼과 무관한 앱 로직 (API 클라이언트, 익명 토큰, 별 수명·자리 계산, 실시간 이벤트).
//        JVM만 있으면 빌드·테스트됩니다.
// :app   Jetpack Compose 앱. 안드로이드 SDK가 필요합니다.
//
// 안드로이드 SDK가 없는 곳에서 :core만 시험하려면 SALSTAR_CORE_ONLY=1 을 주세요.
val coreOnly = System.getenv("SALSTAR_CORE_ONLY") != null

pluginManagement {
    repositories {
        if (System.getenv("SALSTAR_CORE_ONLY") == null) google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        if (!coreOnly) google()
        mavenCentral()
    }
}

rootProject.name = "SalStar"
include(":core")
if (!coreOnly) {
    include(":app")
}
