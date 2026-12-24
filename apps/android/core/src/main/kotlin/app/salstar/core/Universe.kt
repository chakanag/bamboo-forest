package app.salstar.core

/**
 * 별 하나를 우주 어디에 그릴지 정합니다. 웹(web/src/lib/stars.ts)과 같은 계산이라
 * 같은 별은 웹과 앱에서 같은 자리에 뜹니다.
 */
object Universe {
    /** 문자열 → 32비트 해시 (FNV-1a, UTF-16 코드 단위 기준. JS charCodeAt과 같음) */
    fun hashString(s: String): UInt {
        var h = 0x811c9dc5.toInt()
        for (c in s) {
            h = h xor c.code
            h *= 0x01000193
        }
        return h.toUInt()
    }

    /** 시드 하나로 0~1 난수를 계속 뽑는 작은 생성기 (mulberry32) */
    fun seededRandom(seed: UInt): () -> Double {
        var a = seed.toInt()
        return {
            a += 0x6d2b79f5
            var t = a
            t = (t xor (t ushr 15)) * (t or 1)
            t = t xor (t + (t xor (t ushr 7)) * (t or 61))
            (t xor (t ushr 14)).toUInt().toDouble() / 4294967296.0
        }
    }

    data class Point(val x: Double, val y: Double)

    /** 우주 안의 자리 (0~1). 영원히 남는 별은 가운데 띠에 모여 별자리가 됩니다. */
    fun position(star: Star): Point {
        val rand = seededRandom(hashString(star.id))
        return if (star.status == StarStatus.PERMANENT) {
            Point(0.08 + rand() * 0.84, 0.35 + rand() * 0.3)
        } else {
            Point(0.05 + rand() * 0.9, 0.12 + rand() * 0.78)
        }
    }

    /** 별 수에 맞춘 우주 넓이 (화면의 몇 배인지) */
    fun worldScale(starCount: Int): Double = when {
        starCount <= 40 -> 1.0
        starCount <= 160 -> 1.5
        starCount <= 400 -> 2.0
        else -> 2.5
    }

    /** 영원히 남는 별끼리 가까운 별과 이은 별자리 선 (각 별에서 가장 가까운 1개) */
    fun constellationEdges(points: List<Pair<String, Point>>): List<Pair<String, String>> {
        val seen = HashSet<String>()
        val out = ArrayList<Pair<String, String>>()
        for ((aId, a) in points) {
            var best: String? = null
            var bestD = Double.MAX_VALUE
            for ((bId, b) in points) {
                if (aId == bId) continue
                val d = (a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y)
                if (best == null || d < bestD) { best = bId; bestD = d }
            }
            if (best != null) {
                val pair = if (aId < best) aId to best else best to aId
                if (seen.add("${pair.first}|${pair.second}")) out += pair
            }
        }
        return out
    }
}

/** 공유 링크 https://salstar.app/star/{id} 에서 별 id를 꺼냅니다. 다른 주소면 null. */
object StarLinks {
    const val HOST = "salstar.app"

    fun starUrl(id: String, base: String = "https://$HOST"): String =
        "${base.trimEnd('/')}/star/${java.net.URLEncoder.encode(id, "UTF-8").replace("+", "%20")}"

    fun parse(url: String?): String? {
        if (url == null) return null
        val parsed = runCatching { java.net.URI(url) }.getOrNull() ?: return null
        if (parsed.scheme != "https") return null
        val host = parsed.host?.lowercase() ?: return null
        if (host != HOST && host != "www.$HOST") return null
        val parts = (parsed.rawPath ?: "").split('/').filter { it.isNotEmpty() }
        if (parts.size != 2 || parts[0] != "star") return null
        val id = java.net.URLDecoder.decode(parts[1], "UTF-8")
        return id.takeIf { ID_PATTERN.matches(it) }
    }

    private val ID_PATTERN = Regex("^[A-Za-z0-9_-]{1,64}$")
}
