package app.salstar.core

import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Test

class StarStreamTest {
    @Test fun readsEventsAndResyncsAfterReconnect() = runBlocking {
        val server = MockWebServer()
        val body = "retry: 5000\n\nevent: ready\ndata: {}\n\n: ping\n\nevent: star.faded\ndata: {\"id\":\"a\"}\n\n"
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(body))
        server.enqueue(MockResponse().setResponseCode(503))
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(body))
        server.start()
        val store = MemoryTokenStore(token = "t")
        val api = SalStarApi(server.url("/").toString(), store)
        val events = withTimeout(10_000) {
            StarStream(api, minBackoffMillis = 10, maxBackoffMillis = 20).events().take(5).toList()
        }
        assertEquals(
            listOf(StarEvent.Ready, StarEvent.Faded("a"), StarEvent.Resync, StarEvent.Ready, StarEvent.Faded("a")),
            events,
        )
        assertEquals("Bearer t", server.takeRequest().getHeader("Authorization"))
        server.shutdown()
    }
}
