package app.salstar.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import okhttp3.OkHttpClient
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.coroutineContext
import kotlin.math.min

/**
 * 실시간 별 스트림. 끊기면 잠시 기다렸다 다시 붙고, 다시 붙을 때마다 Resync를 내서
 * 화면이 목록을 새로 불러오게 합니다 (끊긴 사이에 놓친 변화를 맞추려고).
 */
class StarStream(
    private val api: SalStarApi,
    http: OkHttpClient = OkHttpClient(),
    private val minBackoffMillis: Long = 2_000,
    private val maxBackoffMillis: Long = 60_000,
) {
    // 스트림은 오래 열려 있으므로 읽기 시간 제한을 끕니다. 서버가 주기적으로 ping을 보냅니다.
    private val client = http.newBuilder().readTimeout(0, TimeUnit.MILLISECONDS).build()

    fun events(): Flow<StarEvent> = flow {
        var backoff = minBackoffMillis
        var first = true
        while (coroutineContext.isActive) {
            try {
                client.newCall(api.streamRequest()).execute().use { response ->
                    if (!response.isSuccessful) throw IOException("stream ${response.code}")
                    if (!first) emit(StarEvent.Resync)
                    first = false
                    backoff = minBackoffMillis
                    val source = response.body?.source() ?: throw IOException("no body")
                    val parser = SseParser()
                    while (coroutineContext.isActive) {
                        val line = source.readUtf8Line() ?: break
                        val message = parser.feed(line) ?: continue
                        StarEvent.parse(message.first, message.second)?.let { emit(it) }
                    }
                }
            } catch (e: IOException) {
                // 아래에서 잠시 쉬고 다시 붙습니다.
            }
            first = false
            delay(backoff)
            backoff = min(maxBackoffMillis, backoff * 2)
        }
    }.flowOn(Dispatchers.IO)
}
