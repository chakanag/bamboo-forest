import Foundation

/// 서버 응답 모양 (app/schemas/post.py, contracts/openapi.json과 맞춥니다).
/// 모르는 필드는 무시하므로 서버가 필드를 더해도 앱이 깨지지 않습니다.
public enum StarStatus: String, Codable, Sendable {
    case active, blinded, expired, permanent

    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = StarStatus(rawValue: raw) ?? .active
    }
}

public struct Star: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var contentType: String
    public var content: String
    public var createdAt: String
    public var ttlSeconds: Int
    public var expiresAt: String?
    public var tags: [String]
    public var views: Int
    public var recommendations: Int
    public var reports: Int
    public var score: Int
    public var brightness: Double
    public var status: StarStatus
    /// 이 별에 이어 쓴 이야기(행성) 수. 앱에서 이야기 화면은 다음 단계에서 붙입니다.
    public var planets: Int

    public init(
        id: String, contentType: String = "text", content: String = "", createdAt: String,
        ttlSeconds: Int = 0, expiresAt: String? = nil, tags: [String] = [], views: Int = 0,
        recommendations: Int = 0, reports: Int = 0, score: Int = 0, brightness: Double = 0,
        status: StarStatus = .active, planets: Int = 0
    ) {
        self.id = id; self.contentType = contentType; self.content = content
        self.createdAt = createdAt; self.ttlSeconds = ttlSeconds; self.expiresAt = expiresAt
        self.tags = tags; self.views = views; self.recommendations = recommendations
        self.reports = reports; self.score = score; self.brightness = brightness; self.status = status
        self.planets = planets
    }

    enum CodingKeys: String, CodingKey {
        case id, content, tags, views, recommendations, reports, score, brightness, status, planets
        case contentType = "content_type", createdAt = "created_at"
        case ttlSeconds = "ttl_seconds", expiresAt = "expires_at"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        contentType = try c.decodeIfPresent(String.self, forKey: .contentType) ?? "text"
        content = try c.decodeIfPresent(String.self, forKey: .content) ?? ""
        createdAt = try c.decodeIfPresent(String.self, forKey: .createdAt) ?? ""
        ttlSeconds = try c.decodeIfPresent(Int.self, forKey: .ttlSeconds) ?? 0
        expiresAt = try c.decodeIfPresent(String.self, forKey: .expiresAt)
        tags = try c.decodeIfPresent([String].self, forKey: .tags) ?? []
        views = try c.decodeIfPresent(Int.self, forKey: .views) ?? 0
        recommendations = try c.decodeIfPresent(Int.self, forKey: .recommendations) ?? 0
        reports = try c.decodeIfPresent(Int.self, forKey: .reports) ?? 0
        score = try c.decodeIfPresent(Int.self, forKey: .score) ?? 0
        brightness = try c.decodeIfPresent(Double.self, forKey: .brightness) ?? 0
        status = try c.decodeIfPresent(StarStatus.self, forKey: .status) ?? .active
        planets = try c.decodeIfPresent(Int.self, forKey: .planets) ?? 0
    }
}

/// 자해·자살 관련 글에 서버가 함께 보내는 도움 안내
public struct SupportNotice: Codable, Equatable, Sendable {
    public var message: String
    public var phone: String
}

/// 별 생성 응답: 별 정보와, 필요할 때 도움 안내
public struct CreatedStar: Decodable, Sendable {
    public var star: Star
    public var support: SupportNotice?

    enum CodingKeys: String, CodingKey { case support }

    public init(from decoder: Decoder) throws {
        star = try Star(from: decoder)
        support = try decoder.container(keyedBy: CodingKeys.self).decodeIfPresent(SupportNotice.self, forKey: .support)
    }
}

public struct StarList: Decodable, Sendable {
    public var posts: [Star]
    public var total: Int
    public var page: Int
    public var perPage: Int

    enum CodingKeys: String, CodingKey { case posts, total, page, perPage = "per_page" }
}

public struct RecommendResult: Decodable, Sendable {
    public var success: Bool
    public var alreadyRecommended: Bool
    public var recommendations: Int
    public var ttlSeconds: Int
    public var score: Int
    public var brightness: Double
    public var isPermanent: Bool
    public var promoted: Bool
    public var message: String?

    enum CodingKeys: String, CodingKey {
        case success, recommendations, score, brightness, promoted, message
        case alreadyRecommended = "already_recommended", ttlSeconds = "ttl_seconds", isPermanent = "is_permanent"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        success = try c.decode(Bool.self, forKey: .success)
        alreadyRecommended = try c.decodeIfPresent(Bool.self, forKey: .alreadyRecommended) ?? false
        recommendations = try c.decodeIfPresent(Int.self, forKey: .recommendations) ?? 0
        ttlSeconds = try c.decodeIfPresent(Int.self, forKey: .ttlSeconds) ?? 0
        score = try c.decodeIfPresent(Int.self, forKey: .score) ?? 0
        brightness = try c.decodeIfPresent(Double.self, forKey: .brightness) ?? 0
        isPermanent = try c.decodeIfPresent(Bool.self, forKey: .isPermanent) ?? false
        promoted = try c.decodeIfPresent(Bool.self, forKey: .promoted) ?? false
        message = try c.decodeIfPresent(String.self, forKey: .message)
    }
}

public struct ReportResult: Decodable, Sendable {
    public var success: Bool
    public var reports: Int
    public var message: String?
}

public struct BlockResult: Decodable, Sendable {
    public var success: Bool
    public var alreadyBlocked: Bool
    public var blockedCount: Int
    public var message: String?

    enum CodingKeys: String, CodingKey {
        case success, message, alreadyBlocked = "already_blocked", blockedCount = "blocked_count"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        success = try c.decode(Bool.self, forKey: .success)
        alreadyBlocked = try c.decodeIfPresent(Bool.self, forKey: .alreadyBlocked) ?? false
        blockedCount = try c.decode(Int.self, forKey: .blockedCount)
        message = try c.decodeIfPresent(String.self, forKey: .message)
    }
}

public struct BlockSummary: Decodable, Sendable {
    public var blockedCount: Int
    enum CodingKeys: String, CodingKey { case blockedCount = "blocked_count" }
}

public struct BlockClearResult: Decodable, Sendable {
    public var cleared: Int
}

struct AnonToken: Decodable { var token: String }

/// 모더레이션 거절 사유 (400·503 응답의 detail.reason)
public enum RejectReason: String, Sendable {
    case personalInfo = "personal_info"
    case blockedWord = "blocked_word"
    case unsafe
    case moderationUnavailable = "moderation_unavailable"
}

public enum RankType: String, Sendable { case views, recommendations = "recs" }
