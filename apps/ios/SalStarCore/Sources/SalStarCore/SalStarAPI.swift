import Foundation

/// 익명 토큰과 초대 코드를 보관하는 곳. 앱은 키체인, 테스트는 메모리로 구현합니다.
public protocol TokenStore: AnyObject, Sendable {
    var token: String? { get set }
    var inviteCode: String? { get set }
}

public final class MemoryTokenStore: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var _token: String?
    private var _invite: String?
    public init(token: String? = nil, inviteCode: String? = nil) { _token = token; _invite = inviteCode }
    public var token: String? {
        get { lock.withLock { _token } }
        set { lock.withLock { _token = newValue } }
    }
    public var inviteCode: String? {
        get { lock.withLock { _invite } }
        set { lock.withLock { _invite = newValue } }
    }
}

/// SalStar API 클라이언트 (웹의 web/src/lib/api.ts, 안드로이드의 SalStarApi.kt와 같은 규칙)
///
/// - 읽기는 토큰 없이 됩니다. 토큰이 있으면 실어서, 차단한 사람의 별이 빠지고 상세 조회가 1인 1회로 셉니다.
/// - 쓰기·공감·신고·차단은 익명 토큰이 필요해서, 없으면 먼저 받아 저장합니다.
/// - 저장된 토큰이 거절되면 버리고 새로 받아 한 번 다시 시도합니다.
/// - 클로즈드 베타 중이면 토큰을 받을 때 초대 코드가 필요합니다. 없거나 틀리면 `APIError.needsInvite`.
public actor SalStarAPI {
    public nonisolated let baseURL: URL
    private nonisolated let store: TokenStore
    private let session: URLSession
    private let userAgent: String
    private var issuing: Task<String, Error>?

    public init(baseURL: URL, store: TokenStore, session: URLSession = .shared, userAgent: String = "SalStar-iOS") {
        self.baseURL = baseURL
        self.store = store
        self.session = session
        self.userAgent = userAgent
    }

    // MARK: 읽기

    public func activeStars(page: Int = 1, perPage: Int = 100) async throws -> StarList {
        try await get(url(["api", "v1", "posts", ""], query: ["page": "\(page)", "per_page": "\(perPage)"]))
    }

    public func permanentStars(page: Int = 1, perPage: Int = 100) async throws -> StarList {
        try await get(url(["api", "v1", "posts", "permanent"], query: ["page": "\(page)", "per_page": "\(perPage)"]))
    }

    public func ranking(_ type: RankType, limit: Int = 10) async throws -> [Star] {
        try await get(url(["api", "v1", "posts", "ranking", type.rawValue], query: ["limit": "\(limit)"]))
    }

    public func star(_ id: String) async throws -> Star {
        try await get(url(["api", "v1", "posts", id]))
    }

    // MARK: 쓰기

    public func createStar(_ content: String) async throws -> CreatedStar {
        let body = try JSONSerialization.data(withJSONObject: [
            "content": content.trimmingCharacters(in: .whitespacesAndNewlines),
            "content_type": "text",
        ])
        return try await authed(url(["api", "v1", "posts", ""]), method: "POST", body: body)
    }

    public func recommend(_ id: String) async throws -> RecommendResult {
        try await authed(url(["api", "v1", "posts", id, "recommend"]), method: "POST")
    }

    public func report(_ id: String) async throws -> ReportResult {
        try await authed(url(["api", "v1", "posts", id, "report"]), method: "POST")
    }

    /// 이 별을 쓴 사람의 별을 앞으로 보지 않습니다.
    public func blockAuthor(_ id: String) async throws -> BlockResult {
        try await authed(url(["api", "v1", "posts", id, "block"]), method: "POST")
    }

    public func blockSummary() async throws -> BlockSummary {
        try await authed(url(["api", "v1", "blocks"]), method: "GET")
    }

    public func clearBlocks() async throws -> BlockClearResult {
        try await authed(url(["api", "v1", "blocks"]), method: "DELETE")
    }

    // MARK: 익명 토큰

    public nonisolated var hasToken: Bool { store.token != nil }

    /// 초대 코드를 저장합니다. 다음에 토큰을 받을 때 씁니다.
    public nonisolated func setInviteCode(_ code: String?) {
        let trimmed = code?.trimmingCharacters(in: .whitespacesAndNewlines)
        store.inviteCode = (trimmed?.isEmpty ?? true) ? nil : trimmed
    }

    /// 이 기기의 익명 ID를 새로 시작합니다. 서버에 남은 기록을 지우지는 않습니다.
    public nonisolated func resetIdentity() { store.token = nil }

    /// 저장된 토큰을 돌려주고, 없으면 새로 받습니다. 동시에 불려도 한 번만 받습니다.
    public func ensureToken() async throws -> String {
        if let token = store.token { return token }
        if let issuing { return try await issuing.value }
        let task = Task { try await self.issueToken() }
        issuing = task
        defer { issuing = nil }
        let token = try await task.value
        store.token = token
        return token
    }

    private func issueToken() async throws -> String {
        var body: Data?
        if let invite = store.inviteCode {
            body = try JSONSerialization.data(withJSONObject: ["invite_code": invite])
        }
        do {
            let issued: AnonToken = try await send(request(url(["api", "v1", "auth", "anonymous"]), method: "POST", body: body, token: nil))
            return issued.token
        } catch let error as APIError {
            if error.code == APIError.inviteInvalid { store.inviteCode = nil }
            throw error
        }
    }

    // MARK: 실시간

    /// 실시간 스트림 요청. 토큰이 있으면 실어서 차단한 사람의 새 별을 받지 않습니다.
    public nonisolated func streamRequest() -> URLRequest {
        var request = URLRequest(url: baseURL.appendingPathComponent("api/v1/stream"))
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        request.timeoutInterval = 24 * 3600
        if let token = store.token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        return request
    }

    // MARK: 내부

    /// 경로 조각을 하나씩 이스케이프해 붙입니다. 빈 조각은 끝의 / 입니다 (FastAPI의 /api/v1/posts/).
    nonisolated func url(_ segments: [String], query: [String: String] = [:]) -> URL {
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "/?#")
        let path = segments.map { $0.addingPercentEncoding(withAllowedCharacters: allowed) ?? $0 }.joined(separator: "/")
        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        let basePath = components.percentEncodedPath.hasSuffix("/") ? String(components.percentEncodedPath.dropLast()) : components.percentEncodedPath
        components.percentEncodedPath = basePath + "/" + path
        if !query.isEmpty {
            components.queryItems = query.keys.sorted().map { URLQueryItem(name: $0, value: query[$0]) }
        }
        return components.url!
    }

    private func request(_ url: URL, method: String, body: Data? = nil, token: String?) -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue(userAgent, forHTTPHeaderField: "User-Agent")
        if body != nil { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        return request
    }

    /// 읽기: 토큰이 있으면 싣고, 거절되면 토큰을 버리고 토큰 없이 다시 읽습니다.
    private func get<T: Decodable>(_ url: URL) async throws -> T {
        let token = store.token
        do {
            return try await send(request(url, method: "GET", token: token))
        } catch let error as APIError where error.status == 401 && token != nil {
            if store.token == token { store.token = nil }
        }
        return try await send(request(url, method: "GET", token: nil))
    }

    /// 토큰이 꼭 필요한 요청. 토큰이 거절되면 새로 받아 한 번 다시 시도합니다.
    private func authed<T: Decodable>(_ url: URL, method: String, body: Data? = nil) async throws -> T {
        let token = try await ensureToken()
        do {
            return try await send(request(url, method: method, body: body, token: token))
        } catch let error as APIError where error.status == 401 {
            if store.token == token { store.token = nil }
        }
        let fresh = try await ensureToken()
        return try await send(request(url, method: method, body: body, token: fresh))
    }

    private func send<T: Decodable>(_ request: URLRequest) async throws -> T {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw APIError.network()
        }
        guard let http = response as? HTTPURLResponse else { throw APIError.network() }
        guard (200..<300).contains(http.statusCode) else {
            throw APIError.from(status: http.statusCode, body: data, retryAfter: http.value(forHTTPHeaderField: "Retry-After"))
        }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw APIError(message: "서버 응답을 읽지 못했어요.", status: http.statusCode)
        }
    }
}
