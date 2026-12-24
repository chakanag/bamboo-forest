package app.salstar.android

import android.app.Application
import android.content.Context
import app.salstar.android.storage.PrefsTokenStore
import app.salstar.core.SalStarApi
import app.salstar.core.StarStream
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/** 앱 전체에서 하나만 쓰는 API 클라이언트와 실시간 스트림 */
class SalStarApplication : Application() {
    val http: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .build()
    }

    val api: SalStarApi by lazy {
        SalStarApi(
            baseUrl = BuildConfig.API_BASE_URL,
            store = PrefsTokenStore(getSharedPreferences("salstar", Context.MODE_PRIVATE)),
            http = http,
            userAgent = "SalStar-Android/${BuildConfig.VERSION_NAME}",
        )
    }

    val stream: StarStream by lazy { StarStream(api, http) }
}
