package app.salstar.core

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/**
 * API 오류. message는 화면에 그대로 보여 줄 수 있는 한국어입니다.
 *
 * @property status HTTP 상태 (연결 실패는 0)
 * @property code 서버가 detail.code로 알려 준 종류 (INVITE_REQUIRED, HUMAN_CHECK_REQUIRED 등)
 * @property retryAfterSeconds 429일 때 다시 시도할 수 있기까지 남은 초
 */
class ApiError(
    message: String,
    val status: Int,
    val code: String? = null,
    val reason: RejectReason? = null,
    val retryAfterSeconds: Long? = null,
) : Exception(message) {

    val needsInvite: Boolean get() = code == INVITE_REQUIRED || code == INVITE_INVALID
    val needsHumanCheck: Boolean get() = code == HUMAN_CHECK_REQUIRED

    companion object {
        const val INVITE_REQUIRED = "INVITE_REQUIRED"
        const val INVITE_INVALID = "INVITE_INVALID"
        const val HUMAN_CHECK_REQUIRED = "HUMAN_CHECK_REQUIRED"
        const val CONTENT_REJECTED = "CONTENT_REJECTED"

        const val NETWORK_MESSAGE = "서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
        const val HUMAN_CHECK_MESSAGE =
            "지금은 앱에서 사람 확인을 할 수 없어요. 잠시 후 다시 시도하거나 웹에서 이용해 주세요."

        private val json = Json { ignoreUnknownKeys = true }

        fun network(): ApiError = ApiError(NETWORK_MESSAGE, 0)

        /** FastAPI 오류 본문에서 사람이 읽을 메시지와 code, reason을 꺼냅니다. */
        fun from(status: Int, body: String?, retryAfter: String? = null): ApiError {
            val root = body?.takeIf { it.isNotBlank() }?.let {
                runCatching { json.parseToJsonElement(it) }.getOrNull()
            } as? JsonObject
            val detail: JsonElement? = root?.get("detail")
            var message: String? = null
            var code: String? = null
            var reason: RejectReason? = null
            when (detail) {
                is JsonPrimitive -> message = detail.contentOrNull
                is JsonObject -> {
                    message = (detail["message"] as? JsonPrimitive)?.contentOrNull
                    code = (detail["code"] as? JsonPrimitive)?.contentOrNull
                    if (code == CONTENT_REJECTED) {
                        reason = RejectReason.fromWire((detail["reason"] as? JsonPrimitive)?.contentOrNull)
                    }
                }
                is JsonArray -> message = ((detail.firstOrNull() as? JsonObject)?.get("msg") as? JsonPrimitive)
                    ?.contentOrNull?.removePrefix("Value error, ")
                else -> Unit
            }
            if (message == null) message = (root?.get("message") as? JsonPrimitive)?.contentOrNull
            if (code == HUMAN_CHECK_REQUIRED) message = HUMAN_CHECK_MESSAGE
            val fallback = when {
                status == 429 -> "요청이 너무 많아요. 잠시 후 다시 시도해 주세요."
                status >= 500 -> "서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요."
                else -> "요청을 처리하지 못했어요."
            }
            val retry = retryAfter?.trim()?.toLongOrNull()?.takeIf { it > 0 }
            return ApiError(message ?: fallback, status, code, reason, retry)
        }
    }
}
