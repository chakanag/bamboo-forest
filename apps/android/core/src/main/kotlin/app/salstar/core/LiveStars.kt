package app.salstar.core

import kotlin.math.max
import kotlin.math.min

/** 화면에서 쓰는 별: 받은 시각(ms)을 같이 들고 다니며 남은 수명을 계산합니다. */
data class LiveStar(val star: Star, val fetchedAtMillis: Long) {
    val id: String get() = star.id
    val isPermanent: Boolean get() = star.status == StarStatus.PERMANENT

    /** 지금 남은 수명(초). 영원히 남는 별은 Long.MAX_VALUE. */
    fun remainingSeconds(nowMillis: Long): Long {
        if (isPermanent) return Long.MAX_VALUE
        val elapsed = (nowMillis - fetchedAtMillis) / 1000
        return max(0, star.ttlSeconds - elapsed)
    }

    /** 별의 반지름(dp). 밝을수록 커집니다. (web/src/lib/stars.ts의 starRadius와 같음) */
    val radius: Double
        get() = if (isPermanent) 5.0 else 2.8 + min(1.0, max(0.0, star.brightness)) * 3.2

    /** 기본 불투명도. 사라질 때가 가까울수록 흐려집니다. */
    fun alpha(nowMillis: Long): Double = when (star.status) {
        StarStatus.PERMANENT -> 1.0
        StarStatus.BLINDED -> 0.25
        else -> 0.2 + 0.8 * min(1.0, remainingSeconds(nowMillis) / 120.0)
    }
}

/** 별 목록을 다루는 순수 함수들 (웹의 events.ts·stars.ts와 같은 규칙) */
object LiveStars {
    /** 서버 응답 별들을 받은 시각과 묶습니다. 같은 id는 하나만, 사라진 별은 뺍니다. */
    fun from(lists: List<List<Star>>, fetchedAtMillis: Long): List<LiveStar> {
        val byId = LinkedHashMap<String, LiveStar>()
        for (list in lists) for (s in list) {
            if (s.status == StarStatus.EXPIRED) continue
            byId[s.id] = LiveStar(s, fetchedAtMillis)
        }
        return byId.values.toList()
    }

    /** 이벤트를 반영한 새 목록. 바뀐 게 없으면 같은 목록을 돌려줍니다. */
    fun apply(stars: List<LiveStar>, event: StarEvent, nowMillis: Long): List<LiveStar> {
        return when (event) {
            is StarEvent.Born -> upsert(stars, LiveStar(event.star, nowMillis))
            is StarEvent.Permanent -> upsert(stars, LiveStar(event.star, nowMillis))
            is StarEvent.Updated -> {
                val i = stars.indexOfFirst { it.id == event.id }
                if (i == -1) return stars
                val cur = stars[i]
                val s = cur.star
                val next = s.copy(
                    views = event.views ?: s.views,
                    recommendations = event.recommendations ?: s.recommendations,
                    reports = event.reports ?: s.reports,
                    score = event.score ?: s.score,
                    brightness = event.brightness ?: s.brightness,
                    ttlSeconds = event.ttlSeconds ?: s.ttlSeconds,
                    tags = event.tags ?: s.tags,
                    planets = event.planets ?: s.planets,
                )
                val fetched = if (event.ttlSeconds != null) nowMillis else cur.fetchedAtMillis
                stars.toMutableList().also { it[i] = LiveStar(next, fetched) }
            }
            is StarEvent.Blinded -> remove(stars, event.id)
            is StarEvent.Faded -> remove(stars, event.id)
            StarEvent.Resync, StarEvent.Ready -> stars
        }
    }

    /** 수명이 다한 별을 뺍니다. */
    fun dropFaded(stars: List<LiveStar>, nowMillis: Long): List<LiveStar> {
        val kept = stars.filter { it.isPermanent || it.remainingSeconds(nowMillis) > 0 }
        return if (kept.size == stars.size) stars else kept
    }

    /** 차단한 사람의 별을 서버가 빼기 전까지 화면에서 바로 지울 때 씁니다. */
    fun remove(stars: List<LiveStar>, id: String): List<LiveStar> {
        val kept = stars.filter { it.id != id }
        return if (kept.size == stars.size) stars else kept
    }

    private fun upsert(stars: List<LiveStar>, live: LiveStar): List<LiveStar> {
        val i = stars.indexOfFirst { it.id == live.id }
        return if (i == -1) stars + live else stars.toMutableList().also { it[i] = live }
    }
}

/** 남은 시간을 짧은 한국어로: "9분 12초", "2시간 3분", "곧 사라져요" */
fun formatRemaining(seconds: Long): String {
    if (seconds == Long.MAX_VALUE) return "영원히 남아요"
    if (seconds <= 0) return "사라졌어요"
    if (seconds < 10) return "곧 사라져요"
    val h = seconds / 3600
    val m = (seconds % 3600) / 60
    val s = seconds % 60
    return when {
        h > 0 -> if (m > 0) "${h}시간 ${m}분" else "${h}시간"
        m > 0 -> if (s > 0) "${m}분 ${s}초" else "${m}분"
        else -> "${s}초"
    }
}
