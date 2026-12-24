// 안드로이드 Gradle 플러그인(AGP)은 :app을 빌드할 때만 불러옵니다.
// SALSTAR_CORE_ONLY=1 이면 :core만 빌드하므로 AGP·안드로이드 SDK가 없어도 됩니다.
buildscript {
    repositories {
        if (System.getenv("SALSTAR_CORE_ONLY") == null) google()
        mavenCentral()
    }
    dependencies {
        if (System.getenv("SALSTAR_CORE_ONLY") == null) {
            classpath("com.android.tools.build:gradle:8.13.0") // gradle/libs.versions.toml의 agp와 같게
        }
    }
}

plugins {
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    alias(libs.plugins.kotlin.compose) apply false
}
