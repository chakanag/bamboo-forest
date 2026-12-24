package app.salstar.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * SalStar API 클라이언트 (웹의 web/src/lib/api.ts와 같은 규칙)
 *
 * - 읽기(목록·상세·랭킹)는 토큰 없이 됩니다. 토큰이 있으면 실어 보내서, 차단한 사람의 별이 빠지고
 *   상세 조회가 1인 1회 조회로 셉니다.
 * - 쓰기·공감·신고·차단은 익명 토큰이 필요해서, 없으면 먼저 받아 기기에 저장합니다.
 * - 저장된 토큰이 거절되면(서버 키가 바뀐 경우 등) 버리고 새로 받아 한 번 다시 시도합니다.
 * - 클로즈드 베타 중이면 토큰을 받을 때 초대 코드가 필요합니다. 없거나 틀리면 ApiError.needsInvite.
 */
class SalStarApi(
    baseUrl: String,
    private val store: TokenStore,
    private val http: OkHttpClient = OkHttpClient(),
    private val userAgent: String = "SalStar-Android",
) {
    private val root: HttpUrl = baseUrl.trimEnd('/').toHttpUrl()
    private val tokenLock = Mutex()

    // ---- 읽기 ----

    suspend fun activeStars(page: Int = 1, perPage: Int = 100): StarList =
        get(url("api/v1/posts/") { addQueryParameter("page", "$page"); addQueryParameter("per_page", "$perPage") }, StarList.serializer())

    suspend fun permanentStars(page: Int = 1, perPage: Int = 100): StarList =
        get(url("api/v1/posts/permanent") { addQueryParameter("page", "$page"); addQueryParameter("per_page", "$perPage") }, StarList.serializer())

    suspend fun ranking(type: RankType, limit: Int = 10): List<Star> =
        get(url("api/v1/posts/ranking/${type.wire}") { addQueryParameter("limit", "$limit") }, ListSerializer(Star.serializer()))

    suspend fun star(id: String): Star = get(url("api/v1/posts") { addPathSegment(id) }, Star.serializer())

    // ---- 쓰기 ----

    suspend fun createStar(content: String): CreatedStar {
        val body = JSON.encodeToString(CreatePostRequest.serializer(), CreatePostRequest(content.trim()))
        return authed(url("api/v1/posts/"), "POST", body, CreatedStar.serializer())
    }

    suspend fun recommend(id: String): RecommendResult =
        authed(url("api/v1/posts") { addPathSegment(id); addPathSegment("recommend") }, "POST", null, RecommendResult.serializer())

    suspend fun report(id: String): ReportResult =
        authed(url("api/v1/posts") { addPathSegment(id); addPathSegment("report") }, "POST", null, ReportResult.serializer())

    /** 이 별을 쓴 사람의 별을 앞으로 보지 않습니다. */
    suspend fun blockAuthor(id: String): BlockResult =
        authed(url("api/v1/posts") { addPathSegment(id); addPathSegment("block") }, "POST", null, BlockResult.serializer())

    suspend fun blockSummary(): BlockSummary =
        authed(url("api/v1/blocks"), "GET", null, BlockSummary.serializer())

    suspend fun clearBlocks(): BlockClearResult =
        authed(url("api/v1/blocks"), "DELETE", null, BlockClearResult.serializer())

    // ---- 익명 토큰 ----

    val hasToken: Boolean get() = store.token != null

    /** 초대 코드를 저장합니다. 다음에 토큰을 받을 때 씁니다. */
    fun setInviteCode(code: String?) {
        store.inviteCode = code?.trim()?.takeIf { it.isNotEmpty() }
    }

    /**
     * 이 기기의 익명 ID를 새로 시작합니다. 내가 쓴 별·공감·차단 기록과 더는 이어지지 않습니다.
     * (서버에 남은 기록을 지우지는 않습니다. 별은 수명이 다하면 사라집니다.)
     */
    fun resetIdentity() {
        store.token = null
    }

    /** 저장된 토큰을 돌려주고, 없으면 새로 받습니다. 동시에 불려도 한 번만 받습니다. */
    suspend fun ensureToken(): String {
        store.token?.let { return it }
        return tokenLock.withLock {
            store.token ?: issueToken().also { store.token = it }
        }
    }

    private suspend fun issueToken(): String {
        val invite = store.inviteCode
        val body = invite?.let { JSON.encodeToString(AnonTokenRequest.serializer(), AnonTokenRequest(it)) }
        val request = request(url("api/v1/auth/anonymous"), "POST", body, token = null)
        return try {
            decode(execute(request), AnonToken.serializer()).token
        } catch (e: ApiError) {
            if (e.code == ApiError.INVITE_INVALID) store.inviteCode = null
            throw e
        }
    }

    // ---- 실시간 ----

    /** 실시간 스트림 요청. 토큰이 있으면 실어서 차단한 사람의 새 별을 받지 않습니다. */
    fun streamRequest(): Request =
        Request.Builder()
            .url(url("api/v1/stream"))
            .header("Accept", "text/event-stream")
            .header("User-Agent", userAgent)
            .apply { store.token?.let { header("Authorization", "Bearer $it") } }
            .build()

    // ---- 내부 ----

    private fun url(path: String, build: HttpUrl.Builder.() -> Unit = {}): HttpUrl {
        val builder = root.newBuilder()
        path.split('/').forEach { builder.addPathSegment(it) }
        return builder.apply(build).build()
    }

    private fun request(url: HttpUrl, method: String, body: String?, token: String?): Request {
        val requestBody = body?.toRequestBody(JSON_TYPE)
            ?: if (method == "POST") ByteArray(0).toRequestBody(null) else null
        return Request.Builder()
            .url(url)
            .method(method, requestBody)
            .header("Accept", "application/json")
            .header("User-Agent", userAgent)
            .apply { token?.let { header("Authorization", "Bearer $it") } }
            .build()
    }

    /** 읽기: 토큰이 있으면 싣고, 거절되면 토큰을 버리고 토큰 없이 다시 읽습니다. */
    private suspend fun <T> get(url: HttpUrl, serializer: KSerializer<T>): T {
        val token = store.token
        try {
            return decode(execute(request(url, "GET", null, token)), serializer)
        } catch (e: ApiError) {
            if (e.status != 401 || token == null) throw e
            if (store.token == token) store.token = null
        }
        return decode(execute(request(url, "GET", null, null)), serializer)
    }

    /** 토큰이 꼭 필요한 요청. 토큰이 거절되면 새로 받아 한 번 다시 시도합니다. */
    private suspend fun <T> authed(url: HttpUrl, method: String, body: String?, serializer: KSerializer<T>): T {
        val token = ensureToken()
        try {
            return decode(execute(request(url, method, body, token)), serializer)
        } catch (e: ApiError) {
            if (e.status != 401) throw e
            tokenLock.withLock { if (store.token == token) store.token = null }
        }
        val fresh = ensureToken()
        return decode(execute(request(url, method, body, fresh)), serializer)
    }

    private fun <T> decode(text: String, serializer: KSerializer<T>): T =
        try {
            JSON.decodeFromString(serializer, text)
        } catch (e: Exception) {
            throw ApiError("서버 응답을 읽지 못했어요.", 200)
        }

    private suspend fun execute(request: Request): String = withContext(Dispatchers.IO) {
        val response = try {
            http.newCall(request).await()
        } catch (e: IOException) {
            throw ApiError.network()
        }
        response.use {
            val text = it.body?.string().orEmpty()
            if (!it.isSuccessful) throw ApiError.from(it.code, text, it.header("Retry-After"))
            text
        }
    }

    companion object {
        val JSON = Json { ignoreUnknownKeys = true; explicitNulls = false; coerceInputValues = true; encodeDefaults = true }
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}

enum class RankType(val wire: String) { VIEWS("views"), RECOMMENDATIONS("recs") }

private suspend fun Call.await(): Response = suspendCancellableCoroutine { cont ->
    cont.invokeOnCancellation { runCatching { cancel() } }
    enqueue(object : Callback {
        override fun onFailure(call: Call, e: IOException) {
            if (cont.isActive) cont.resumeWithException(e)
        }

        override fun onResponse(call: Call, response: Response) {
            cont.resume(response)
        }
    })
}
