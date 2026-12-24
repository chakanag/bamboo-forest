package app.salstar.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * 서버 응답 모양 (app/schemas/post.py, contracts/openapi.json과 맞춥니다).
 * 모르는 필드는 무시하므로 서버가 필드를 더해도 앱이 깨지지 않습니다.
 */
@Serializable
enum class StarStatus {
    @SerialName("active") ACTIVE,
    @SerialName("blinded") BLINDED,
    @SerialName("expired") EXPIRED,
    @SerialName("permanent") PERMANENT,
}

@Serializable
data class Star(
    val id: String,
    @SerialName("content_type") val contentType: String = "text",
    val content: String = "",
    @SerialName("created_at") val createdAt: String,
    @SerialName("ttl_seconds") val ttlSeconds: Long = 0,
    @SerialName("expires_at") val expiresAt: String? = null,
    val tags: List<String> = emptyList(),
    val views: Int = 0,
    val recommendations: Int = 0,
    val reports: Int = 0,
    val score: Int = 0,
    val brightness: Double = 0.0,
    val status: StarStatus = StarStatus.ACTIVE,
    /** 이 별에 이어 쓴 이야기(행성) 수. 앱에서 이야기 화면은 다음 단계에서 붙입니다. */
    val planets: Int = 0,
)

/** 자해·자살 관련 글에 서버가 함께 보내는 도움 안내 */
@Serializable
data class SupportNotice(val message: String, val phone: String)

/** 별 생성 응답: 별 정보와, 필요할 때 도움 안내 */
@Serializable
data class CreatedStar(
    val id: String,
    @SerialName("content_type") val contentType: String = "text",
    val content: String = "",
    @SerialName("created_at") val createdAt: String,
    @SerialName("ttl_seconds") val ttlSeconds: Long = 0,
    @SerialName("expires_at") val expiresAt: String? = null,
    val tags: List<String> = emptyList(),
    val views: Int = 0,
    val recommendations: Int = 0,
    val reports: Int = 0,
    val score: Int = 0,
    val brightness: Double = 0.0,
    val status: StarStatus = StarStatus.ACTIVE,
    val support: SupportNotice? = null,
    val planets: Int = 0,
) {
    fun toStar() = Star(
        id, contentType, content, createdAt, ttlSeconds, expiresAt, tags,
        views, recommendations, reports, score, brightness, status, planets,
    )
}

@Serializable
data class StarList(
    val posts: List<Star>,
    val total: Int,
    val page: Int,
    @SerialName("per_page") val perPage: Int,
)

@Serializable
data class RecommendResult(
    val success: Boolean,
    @SerialName("already_recommended") val alreadyRecommended: Boolean = false,
    val recommendations: Int,
    @SerialName("ttl_seconds") val ttlSeconds: Long = 0,
    val score: Int = 0,
    val brightness: Double = 0.0,
    @SerialName("is_permanent") val isPermanent: Boolean = false,
    val promoted: Boolean = false,
    val message: String? = null,
)

@Serializable
data class ReportResult(
    val success: Boolean,
    @SerialName("already_reported") val alreadyReported: Boolean = false,
    val reports: Int,
    val message: String? = null,
)

@Serializable
data class BlockResult(
    val success: Boolean,
    @SerialName("already_blocked") val alreadyBlocked: Boolean = false,
    @SerialName("blocked_count") val blockedCount: Int,
    val message: String? = null,
)

@Serializable
data class BlockSummary(@SerialName("blocked_count") val blockedCount: Int)

@Serializable
data class BlockClearResult(val cleared: Int)

@Serializable
internal data class AnonToken(val token: String)

@Serializable
internal data class AnonTokenRequest(
    @SerialName("invite_code") val inviteCode: String? = null,
)

@Serializable
internal data class CreatePostRequest(
    val content: String,
    @SerialName("content_type") val contentType: String = "text",
)

/** 모더레이션 거절 사유 (400·503 응답의 detail.reason) */
enum class RejectReason(val wire: String) {
    PERSONAL_INFO("personal_info"),
    BLOCKED_WORD("blocked_word"),
    UNSAFE("unsafe"),
    MODERATION_UNAVAILABLE("moderation_unavailable");

    companion object {
        fun fromWire(value: String?): RejectReason? = entries.firstOrNull { it.wire == value }
    }
}
