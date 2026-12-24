package app.salstar.core

import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class SalStarApiTest {
    private lateinit var server: MockWebServer
    private lateinit var store: MemoryTokenStore
    private lateinit var api: SalStarApi
    private val issued = AtomicInteger()

    private val starJson = """{"id":"post_a","content":"안녕","created_at":"2026-12-24T00:00:00+00:00","ttl_seconds":600,"status":"active"}"""

    /** 경로별 응답을 정하는 작은 가짜 서버 */
    private var routes: (RecordedRequest) -> MockResponse = { MockResponse().setResponseCode(404) }

    @Before fun setUp() {
        server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest) = routes(request)
        }
        server.start()
        store = MemoryTokenStore()
        api = SalStarApi(server.url("/").toString(), store)
    }

    @After fun tearDown() = server.shutdown()

    private fun json(code: Int, body: String) =
        MockResponse().setResponseCode(code).setHeader("Content-Type", "application/json").setBody(body)

    private fun issueToken(req: RecordedRequest): MockResponse? =
        if (req.path == "/api/v1/auth/anonymous") json(201, """{"token":"tok${issued.incrementAndGet()}","token_type":"bearer"}""") else null

    @Test fun readsWithoutTokenWhenNoneSaved() = runBlocking {
        routes = { json(200, """{"posts":[$starJson],"total":1,"page":1,"per_page":100}""") }
        val list = api.activeStars()
        assertEquals("안녕", list.posts.single().content)
        val req = server.takeRequest()
        assertEquals("/api/v1/posts/?page=1&per_page=100", req.path)
        assertNull(req.getHeader("Authorization"))
    }

    @Test fun readsSendSavedTokenSoBlocksApply() = runBlocking {
        store.token = "saved"
        routes = { json(200, "[$starJson]") }
        api.ranking(RankType.RECOMMENDATIONS, 5)
        val req = server.takeRequest()
        assertEquals("/api/v1/posts/ranking/recs?limit=5", req.path)
        assertEquals("Bearer saved", req.getHeader("Authorization"))
    }

    @Test fun readRetriesWithoutRejectedToken() = runBlocking {
        store.token = "old"
        routes = { req ->
            if (req.getHeader("Authorization") != null) json(401, """{"detail":"익명 토큰이 올바르지 않아요."}""")
            else json(200, starJson)
        }
        assertEquals("post_a", api.star("post_a").id)
        assertNull(store.token)
    }

    @Test fun writeIssuesTokenOnceAndSavesIt() = runBlocking {
        routes = { req -> issueToken(req) ?: json(201, starJson.dropLast(1) + ""","support":null}""") }
        val created = api.createStar("  안녕  ")
        assertEquals("post_a", created.id)
        assertEquals("tok1", store.token)
        server.takeRequest() // 토큰
        val post = server.takeRequest()
        assertEquals("Bearer tok1", post.getHeader("Authorization"))
        assertEquals("""{"content":"안녕","content_type":"text"}""", post.body.readUtf8())
    }

    @Test fun concurrentCallsShareOneTokenRequest() = runBlocking {
        routes = { req -> issueToken(req) ?: json(200, """{"success":true,"recommendations":1}""") }
        listOf("a", "b", "c").map { async { api.recommend(it) } }.awaitAll()
        assertEquals(1, issued.get())
    }

    @Test fun rejectedTokenIsRenewedOnce() = runBlocking {
        store.token = "stale"
        routes = { req ->
            issueToken(req) ?: if (req.getHeader("Authorization") == "Bearer stale") json(401, "{}")
            else json(200, """{"success":true,"reports":1,"message":"게시글이 신고되었습니다."}""")
        }
        assertEquals(1, api.report("post_a").reports)
        assertEquals("tok1", store.token)
    }

    @Test fun inviteCodeIsSentAndBadCodeForgotten() = runBlocking {
        api.setInviteCode("  BETA-1  ")
        routes = { req ->
            if (req.path == "/api/v1/auth/anonymous") {
                json(403, """{"detail":{"code":"INVITE_INVALID","message":"쓸 수 없는 초대 코드예요. 코드를 다시 확인해 주세요."}}""")
            } else json(500, "{}")
        }
        try {
            api.blockAuthor("post_a")
            fail("초대 코드 오류가 나야 해요")
        } catch (e: ApiError) {
            assertTrue(e.needsInvite)
            assertEquals("쓸 수 없는 초대 코드예요. 코드를 다시 확인해 주세요.", e.message)
        }
        assertEquals("""{"invite_code":"BETA-1"}""", server.takeRequest().body.readUtf8())
        assertNull(store.inviteCode)
    }

    @Test fun mapsModerationRejection() = runBlocking {
        store.token = "t"
        routes = {
            json(400, """{"detail":{"code":"CONTENT_REJECTED","reason":"personal_info","message":"전화번호 같은 개인정보는 올릴 수 없어요."}}""")
        }
        try {
            api.createStar("010-0000-0000")
            fail()
        } catch (e: ApiError) {
            assertEquals(RejectReason.PERSONAL_INFO, e.reason)
            assertEquals("전화번호 같은 개인정보는 올릴 수 없어요.", e.message)
        }
    }

    @Test fun rateLimitCarriesRetryAfter() = runBlocking {
        store.token = "t"
        routes = { json(429, """{"detail":"요청이 너무 많아요."}""").setHeader("Retry-After", "12") }
        try {
            api.recommend("a"); fail()
        } catch (e: ApiError) {
            assertEquals(429, e.status)
            assertEquals(12L, e.retryAfterSeconds)
        }
    }

    @Test fun humanCheckGivesAppMessage() = runBlocking {
        routes = { json(403, """{"detail":{"code":"HUMAN_CHECK_REQUIRED","site_key":"k","message":"사람인지 한 번만 확인할게요."}}""") }
        try {
            api.ensureToken(); fail()
        } catch (e: ApiError) {
            assertTrue(e.needsHumanCheck)
            assertEquals(ApiError.HUMAN_CHECK_MESSAGE, e.message)
        }
    }

    @Test fun networkFailureIsFriendly() = runBlocking {
        server.shutdown()
        try {
            api.activeStars(); fail()
        } catch (e: ApiError) {
            assertEquals(0, e.status)
            assertEquals(ApiError.NETWORK_MESSAGE, e.message)
        }
    }

    @Test fun blocksEndpoints() = runBlocking {
        store.token = "t"
        routes = { req ->
            when (req.method to req.path) {
                "POST" to "/api/v1/posts/post_a/block" -> json(200, """{"success":true,"blocked_count":1,"message":"이 사람의 별은 이제 보이지 않아요."}""")
                "GET" to "/api/v1/blocks" -> json(200, """{"blocked_count":1}""")
                "DELETE" to "/api/v1/blocks" -> json(200, """{"cleared":1}""")
                else -> json(404, "{}")
            }
        }
        assertEquals(1, api.blockAuthor("post_a").blockedCount)
        assertEquals(1, api.blockSummary().blockedCount)
        assertEquals(1, api.clearBlocks().cleared)
    }

    @Test fun idsAreEscapedInPaths() = runBlocking {
        routes = { json(200, starJson) }
        api.star("a/../admin")
        assertEquals("/api/v1/posts/a%2F..%2Fadmin", server.takeRequest().path)
    }

    @Test fun resetIdentityForgetsToken() {
        store.token = "t"
        assertTrue(api.hasToken)
        api.resetIdentity()
        assertFalse(api.hasToken)
    }

    @Test fun streamRequestCarriesToken() {
        store.token = "t"
        val req = api.streamRequest()
        assertEquals("Bearer t", req.header("Authorization"))
        assertEquals("text/event-stream", req.header("Accept"))
        assertTrue(req.url.toString().endsWith("/api/v1/stream"))
    }
}
