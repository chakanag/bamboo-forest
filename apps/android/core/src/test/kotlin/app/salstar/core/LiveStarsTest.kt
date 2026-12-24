package app.salstar.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveStarsTest {
    @Test fun remainingCountsFromFetchTime() {
        val live = LiveStar(star("a", ttl = 600), fetchedAtMillis = 1_000_000)
        assertEquals(600, live.remainingSeconds(1_000_000))
        assertEquals(540, live.remainingSeconds(1_060_000))
        assertEquals(0, live.remainingSeconds(9_000_000))
        assertEquals(Long.MAX_VALUE, LiveStar(star("p", StarStatus.PERMANENT), 0).remainingSeconds(10))
    }

    @Test fun alphaFadesInLastTwoMinutes() {
        val live = LiveStar(star("a", ttl = 600), 0)
        assertEquals(1.0, live.alpha(0), 1e-9)
        assertEquals(0.6, live.alpha(540_000), 1e-9) // 60초 남음
        assertEquals(0.25, LiveStar(star("b", StarStatus.BLINDED), 0).alpha(0), 1e-9)
    }

    @Test fun radiusGrowsWithBrightness() {
        assertEquals(2.8, LiveStar(star("a", brightness = 0.0), 0).radius, 1e-9)
        assertEquals(6.0, LiveStar(star("a", brightness = 1.0), 0).radius, 1e-9)
        assertEquals(6.0, LiveStar(star("a", brightness = 9.0), 0).radius, 1e-9)
        assertEquals(5.0, LiveStar(star("p", StarStatus.PERMANENT), 0).radius, 1e-9)
    }

    @Test fun fromDedupesAndDropsExpired() {
        val stars = LiveStars.from(
            listOf(listOf(star("a"), star("x", StarStatus.EXPIRED)), listOf(star("a", StarStatus.PERMANENT))),
            5,
        )
        assertEquals(listOf("a"), stars.map { it.id })
        assertTrue(stars[0].isPermanent)
    }

    @Test fun appliesEvents() {
        var list = LiveStars.from(listOf(listOf(star("a"))), 0)
        list = LiveStars.apply(list, StarEvent.Born(star("b")), 10)
        assertEquals(listOf("a", "b"), list.map { it.id })

        list = LiveStars.apply(list, StarEvent.Updated("a", recommendations = 3, ttlSeconds = 900), 2_000)
        assertEquals(3, list[0].star.recommendations)
        assertEquals(900, list[0].star.ttlSeconds)
        assertEquals(2_000, list[0].fetchedAtMillis)

        val same = LiveStars.apply(list, StarEvent.Updated("nope", views = 1), 0)
        assertSame(list, same)

        list = LiveStars.apply(list, StarEvent.Permanent(star("b", StarStatus.PERMANENT)), 0)
        assertTrue(list[1].isPermanent)
        list = LiveStars.apply(list, StarEvent.Faded("a"), 0)
        list = LiveStars.apply(list, StarEvent.Blinded("b"), 0)
        assertTrue(list.isEmpty())
    }

    @Test fun dropsFadedStars() {
        val list = LiveStars.from(listOf(listOf(star("a", ttl = 10), star("p", StarStatus.PERMANENT))), 0)
        assertSame(list, LiveStars.dropFaded(list, 5_000))
        assertEquals(listOf("p"), LiveStars.dropFaded(list, 20_000).map { it.id })
    }

    @Test fun formatsRemaining() {
        assertEquals("9분 12초", formatRemaining(552))
        assertEquals("2시간 3분", formatRemaining(7380 + 3))
        assertEquals("2시간", formatRemaining(7200))
        assertEquals("곧 사라져요", formatRemaining(5))
        assertEquals("사라졌어요", formatRemaining(0))
        assertEquals("영원히 남아요", formatRemaining(Long.MAX_VALUE))
    }

    @Test fun parsesStreamEvents() {
        val born = StarEvent.parse(
            "star.born",
            """{"id":"a","content":"안녕","created_at":"2026-12-24T00:00:00+00:00","ttl_seconds":600,"status":"active","new_field":1}""",
        )
        assertEquals("안녕", (born as StarEvent.Born).star.content)
        val upd = StarEvent.parse("star.updated", """{"id":"a","views":4,"ttl_seconds":610,"planets":3}""") as StarEvent.Updated
        assertEquals(4, upd.views)
        assertEquals(3, upd.planets)
        assertNull(StarEvent.parse("reply.born", """{"id":"r","star_id":"a"}""")) // 이야기 화면은 아직 없음
        assertNull(upd.recommendations)
        assertEquals(StarEvent.Faded("a"), StarEvent.parse("star.faded", """{"id":"a"}"""))
        assertEquals(StarEvent.Resync, StarEvent.parse("resync", "{}"))
        assertNull(StarEvent.parse("star.faded", "not json"))
        assertNull(StarEvent.parse("star.unknown", """{"id":"a"}"""))
    }

    @Test fun sseParserJoinsLinesAndSkipsComments() {
        val p = SseParser()
        val out = mutableListOf<Pair<String, String>>()
        for (line in listOf("retry: 5000", "", "event: ready", "data: {}", "", ": ping", "", "event: star.faded", "data: {\"id\":", "data: \"a\"}", "")) {
            p.feed(line)?.let { out += it }
        }
        assertEquals(listOf("ready" to "{}", "star.faded" to "{\"id\":\n\"a\"}"), out)
    }
}
