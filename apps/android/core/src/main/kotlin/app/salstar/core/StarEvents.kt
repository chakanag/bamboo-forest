package app.salstar.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull

/**
 * 실시간 별 이벤트 (서버의 GET /api/v1/stream, app/services/events.py와 맞춥니다)
 */
sealed interface StarEvent {
    data class Born(val star: Star) : StarEvent
    data class Permanent(val star: Star) : StarEvent
    /** 바뀐 값만 들어 있습니다. null은 바뀌지 않았다는 뜻입니다. */
    data class Updated(
        val id: String,
        val views: Int? = null,
        val recommendations: Int? = null,
        val reports: Int? = null,
        val score: Int? = null,
        val brightness: Double? = null,
        val ttlSeconds: Long? = null,
        val tags: List<String>? = null,
        val planets: Int? = null,
    ) : StarEvent
    data class Blinded(val id: String) : StarEvent
    data class Faded(val id: String) : StarEvent
    /** 놓친 이벤트가 있을 수 있어요. 목록을 다시 불러옵니다. */
    data object Resync : StarEvent
    /** 연결됨 */
    data object Ready : StarEvent

    companion object {
        /** SSE 메시지 하나를 이벤트로 읽습니다. 모르는 종류나 깨진 data는 null. */
        fun parse(type: String, data: String): StarEvent? {
            if (type == "resync") return Resync
            if (type == "ready") return Ready
            val obj = runCatching { SalStarApi.JSON.parseToJsonElement(data) }.getOrNull() as? JsonObject
                ?: return null
            val id = (obj["id"] as? JsonPrimitive)?.contentOrNull ?: return null
            return when (type) {
                "star.born" -> runCatching { Born(SalStarApi.JSON.decodeFromJsonElement(Star.serializer(), obj)) }.getOrNull()
                "star.permanent" -> runCatching { Permanent(SalStarApi.JSON.decodeFromJsonElement(Star.serializer(), obj)) }.getOrNull()
                "star.updated" -> Updated(
                    id = id,
                    views = obj.int("views"),
                    recommendations = obj.int("recommendations"),
                    reports = obj.int("reports"),
                    score = obj.int("score"),
                    brightness = (obj["brightness"] as? JsonPrimitive)?.doubleOrNull,
                    ttlSeconds = (obj["ttl_seconds"] as? JsonPrimitive)?.longOrNull,
                    tags = (obj["tags"] as? kotlinx.serialization.json.JsonArray)
                        ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull },
                    planets = obj.int("planets"),
                )
                "star.blinded" -> Blinded(id)
                "star.faded" -> Faded(id)
                else -> null
            }
        }

        private fun JsonObject.int(key: String) = (this[key] as? JsonPrimitive)?.intOrNull
    }
}

/**
 * SSE 본문을 한 줄씩 받아 (event, data) 묶음으로 만드는 파서.
 * 주석(: ping)과 retry: 줄은 버립니다. 여러 줄 data는 줄바꿈으로 잇습니다.
 */
class SseParser {
    private var event = "message"
    private val data = StringBuilder()
    private var hasData = false

    /** 한 줄을 넣고, 메시지가 끝났으면 (event, data)를 돌려줍니다. */
    fun feed(line: String): Pair<String, String>? {
        if (line.isEmpty()) {
            if (!hasData) { event = "message"; return null }
            val out = event to data.toString()
            event = "message"; data.setLength(0); hasData = false
            return out
        }
        if (line.startsWith(":")) return null
        val colon = line.indexOf(':')
        val field = if (colon == -1) line else line.substring(0, colon)
        var value = if (colon == -1) "" else line.substring(colon + 1)
        if (value.startsWith(" ")) value = value.substring(1)
        when (field) {
            "event" -> event = value
            "data" -> { if (hasData) data.append('\n'); data.append(value); hasData = true }
        }
        return null
    }
}
