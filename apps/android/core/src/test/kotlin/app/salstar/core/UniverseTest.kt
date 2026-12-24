package app.salstar.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UniverseTest {
    /** 기대값은 웹의 web/src/lib/stars.ts를 node로 돌려 얻었습니다. 웹과 앱에서 별이 같은 자리에 떠야 합니다. */
    @Test fun matchesWebHashAndRandom() {
        assertEquals(3330512590u, Universe.hashString("post_abc123def456"))
        assertEquals(1078457491u, Universe.hashString("별"))
        val r = Universe.seededRandom(Universe.hashString("post_abc123def456"))
        assertEquals(0.4181447899900377, r(), 1e-15)
        assertEquals(0.5714753135107458, r(), 1e-15)
        val r2 = Universe.seededRandom(Universe.hashString("post_000000000000"))
        assertEquals(0.012899234890937805, r2(), 1e-15)
        assertEquals(0.853612422477454, r2(), 1e-15)
    }

    @Test fun permanentStarsSitInMiddleBand() {
        val p = Universe.position(star("post_abc123def456", StarStatus.PERMANENT))
        assertEquals(0.08 + 0.4181447899900377 * 0.84, p.x, 1e-12)
        assertEquals(0.35 + 0.5714753135107458 * 0.3, p.y, 1e-12)
    }

    @Test fun worldScaleSteps() {
        assertEquals(1.0, Universe.worldScale(40), 0.0)
        assertEquals(1.5, Universe.worldScale(41), 0.0)
        assertEquals(2.5, Universe.worldScale(1000), 0.0)
    }

    @Test fun constellationLinksNearest() {
        val edges = Universe.constellationEdges(
            listOf(
                "a" to Universe.Point(0.0, 0.0),
                "b" to Universe.Point(0.1, 0.0),
                "c" to Universe.Point(0.9, 0.9),
            ),
        )
        assertEquals(listOf("a" to "b", "b" to "c"), edges)
    }

    @Test fun parsesShareLinks() {
        assertEquals("post_abc", StarLinks.parse("https://salstar.app/star/post_abc"))
        assertEquals("post_abc", StarLinks.parse("https://www.salstar.app/star/post_abc?x=1"))
        assertNull(StarLinks.parse("http://salstar.app/star/post_abc"))
        assertNull(StarLinks.parse("https://evil.example/star/post_abc"))
        assertNull(StarLinks.parse("https://salstar.app.evil.example/star/post_abc"))
        assertNull(StarLinks.parse("https://salstar.app/admin"))
        assertNull(StarLinks.parse("https://salstar.app/star/../admin"))
        assertNull(StarLinks.parse(null))
        assertEquals("https://salstar.app/star/post_abc", StarLinks.starUrl("post_abc"))
    }
}

internal fun star(
    id: String,
    status: StarStatus = StarStatus.ACTIVE,
    ttl: Long = 600,
    brightness: Double = 0.0,
) = Star(id = id, content = "내용 $id", createdAt = "2026-12-24T00:00:00+00:00", ttlSeconds = ttl, brightness = brightness, status = status)
