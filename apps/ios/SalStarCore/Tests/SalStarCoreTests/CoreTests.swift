import XCTest
@testable import SalStarCore

func makeStar(_ id: String, _ status: StarStatus = .active, ttl: Int = 600, brightness: Double = 0) -> Star {
    Star(id: id, content: "내용 \(id)", createdAt: "2026-12-24T00:00:00+00:00", ttlSeconds: ttl, brightness: brightness, status: status)
}

final class UniverseTests: XCTestCase {
    /// 기대값은 웹의 web/src/lib/stars.ts를 node로 돌려 얻었습니다. 웹·안드로이드와 같은 자리에 떠야 합니다.
    func testMatchesWebHashAndRandom() {
        XCTAssertEqual(Universe.hashString("post_abc123def456"), 3330512590)
        XCTAssertEqual(Universe.hashString("별"), 1078457491)
        let r = Universe.seededRandom(Universe.hashString("post_abc123def456"))
        XCTAssertEqual(r(), 0.4181447899900377, accuracy: 1e-15)
        XCTAssertEqual(r(), 0.5714753135107458, accuracy: 1e-15)
        let r2 = Universe.seededRandom(Universe.hashString("post_000000000000"))
        XCTAssertEqual(r2(), 0.012899234890937805, accuracy: 1e-15)
        XCTAssertEqual(r2(), 0.853612422477454, accuracy: 1e-15)
    }

    func testPermanentBand() {
        let p = Universe.position(makeStar("post_abc123def456", .permanent))
        XCTAssertEqual(p.x, 0.08 + 0.4181447899900377 * 0.84, accuracy: 1e-12)
        XCTAssertEqual(p.y, 0.35 + 0.5714753135107458 * 0.3, accuracy: 1e-12)
    }

    func testConstellation() {
        let edges = Universe.constellationEdges([
            ("a", .init(x: 0, y: 0)), ("b", .init(x: 0.1, y: 0)), ("c", .init(x: 0.9, y: 0.9)),
        ])
        XCTAssertEqual(edges.map { "\($0.0)-\($0.1)" }, ["a-b", "b-c"])
    }

    func testLinks() {
        XCTAssertEqual(StarLinks.parse(URL(string: "https://salstar.app/star/post_abc")), "post_abc")
        XCTAssertEqual(StarLinks.parse(URL(string: "https://www.salstar.app/star/post_abc?x=1")), "post_abc")
        XCTAssertNil(StarLinks.parse(URL(string: "http://salstar.app/star/post_abc")))
        XCTAssertNil(StarLinks.parse(URL(string: "https://salstar.app.evil.example/star/post_abc")))
        XCTAssertNil(StarLinks.parse(URL(string: "https://salstar.app/admin")))
        XCTAssertEqual(StarLinks.starURL("post_abc").absoluteString, "https://salstar.app/star/post_abc")
    }
}

final class LiveStarsTests: XCTestCase {
    let t0 = Date(timeIntervalSince1970: 1_000)

    func testRemainingAndAlpha() {
        let live = LiveStar(star: makeStar("a"), fetchedAt: t0)
        XCTAssertEqual(live.remainingSeconds(at: t0.addingTimeInterval(60)), 540)
        XCTAssertEqual(live.alpha(at: t0.addingTimeInterval(540)), 0.6, accuracy: 1e-9)
        XCTAssertNil(LiveStar(star: makeStar("p", .permanent), fetchedAt: t0).remainingSeconds(at: t0))
        XCTAssertEqual(LiveStar(star: makeStar("a", brightness: 9), fetchedAt: t0).radius, 6, accuracy: 1e-9)
    }

    func testEvents() {
        var list = LiveStars.from([[makeStar("a"), makeStar("x", .expired)], [makeStar("a", .permanent)]], fetchedAt: t0)
        XCTAssertEqual(list.map(\.id), ["a"])
        XCTAssertTrue(list[0].isPermanent)
        list = LiveStars.apply(list, .born(makeStar("b")), now: t0)
        list = LiveStars.apply(list, .updated(.init(id: "b", recommendations: 3, ttlSeconds: 900)), now: t0.addingTimeInterval(5))
        XCTAssertEqual(list[1].star.recommendations, 3)
        XCTAssertEqual(list[1].fetchedAt, t0.addingTimeInterval(5))
        list = LiveStars.apply(list, .faded("a"), now: t0)
        list = LiveStars.apply(list, .blinded("b"), now: t0)
        XCTAssertTrue(list.isEmpty)
    }

    func testFormat() {
        XCTAssertEqual(formatRemaining(552), "9분 12초")
        XCTAssertEqual(formatRemaining(7200), "2시간")
        XCTAssertEqual(formatRemaining(5), "곧 사라져요")
        XCTAssertEqual(formatRemaining(nil), "영원히 남아요")
    }

    func testParseEventsAndSSE() {
        let born = StarEvent.parse(type: "star.born", data: #"{"id":"a","content":"안녕","created_at":"x","ttl_seconds":600,"status":"active","new":1}"#)
        if case .born(let s)? = born { XCTAssertEqual(s.content, "안녕") } else { XCTFail() }
        XCTAssertEqual(StarEvent.parse(type: "star.faded", data: #"{"id":"a"}"#), .faded("a"))
        XCTAssertNil(StarEvent.parse(type: "star.faded", data: "nope"))
        XCTAssertNil(StarEvent.parse(type: "star.unknown", data: #"{"id":"a"}"#))

        var p = SSEParser()
        var out: [String] = []
        for line in ["retry: 5000", "", "event: ready", "data: {}", "", ": ping", "", "event: star.faded", "data: {\"id\":", "data: \"a\"}", ""] {
            if let m = p.feed(line) { out.append("\(m.0)|\(m.1)") }
        }
        XCTAssertEqual(out, ["ready|{}", "star.faded|{\"id\":\n\"a\"}"])
    }
}

/// 가짜 서버: URLProtocol로 요청을 가로채 정해 둔 응답을 돌려줍니다.
final class StubProtocol: URLProtocol {
    nonisolated(unsafe) static var handler: ((URLRequest) -> (Int, String, [String: String]))?
    nonisolated(unsafe) static var requests: [URLRequest] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        var req = request
        if req.httpBody == nil, let stream = req.httpBodyStream {
            stream.open(); var data = Data(); let buf = UnsafeMutablePointer<UInt8>.allocate(capacity: 4096)
            while stream.hasBytesAvailable { let n = stream.read(buf, maxLength: 4096); if n <= 0 { break }; data.append(buf, count: n) }
            buf.deallocate(); stream.close(); req.httpBody = data
        }
        Self.requests.append(req)
        let (code, body, headers) = Self.handler?(req) ?? (404, "{}", [:])
        let response = HTTPURLResponse(url: req.url!, statusCode: code, httpVersion: nil, headerFields: headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

final class APITests: XCTestCase {
    var store: MemoryTokenStore!
    var api: SalStarAPI!
    let starJSON = #"{"id":"post_a","content":"안녕","created_at":"2026-12-24T00:00:00+00:00","ttl_seconds":600,"status":"active"}"#

    override func setUp() {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [StubProtocol.self]
        StubProtocol.requests = []
        store = MemoryTokenStore()
        api = SalStarAPI(baseURL: URL(string: "https://api.test")!, store: store, session: URLSession(configuration: config))
    }

    func testReadWithoutToken() async throws {
        StubProtocol.handler = { _ in (200, #"{"posts":[\#(self.starJSON)],"total":1,"page":1,"per_page":100}"#, [:]) }
        let list = try await api.activeStars()
        XCTAssertEqual(list.posts.first?.content, "안녕")
        XCTAssertEqual(StubProtocol.requests[0].url?.absoluteString, "https://api.test/api/v1/posts/?page=1&per_page=100")
        XCTAssertNil(StubProtocol.requests[0].value(forHTTPHeaderField: "Authorization"))
    }

    func testWriteIssuesTokenAndSendsIt() async throws {
        StubProtocol.handler = { req in
            req.url!.path == "/api/v1/auth/anonymous" ? (201, #"{"token":"tok1","token_type":"bearer"}"#, [:]) : (201, self.starJSON, [:])
        }
        let created = try await api.createStar("  안녕  ")
        XCTAssertEqual(created.star.id, "post_a")
        XCTAssertEqual(store.token, "tok1")
        XCTAssertEqual(StubProtocol.requests[1].value(forHTTPHeaderField: "Authorization"), "Bearer tok1")
        let body = try JSONSerialization.jsonObject(with: StubProtocol.requests[1].httpBody!) as! [String: String]
        XCTAssertEqual(body["content"], "안녕")
    }

    func testRejectedTokenRenewedOnce() async throws {
        store.token = "stale"
        StubProtocol.handler = { req in
            if req.url!.path == "/api/v1/auth/anonymous" { return (201, #"{"token":"tok2"}"#, [:]) }
            if req.value(forHTTPHeaderField: "Authorization") == "Bearer stale" { return (401, "{}", [:]) }
            return (200, #"{"success":true,"reports":1}"#, [:])
        }
        let r = try await api.report("post_a")
        XCTAssertEqual(r.reports, 1)
        XCTAssertEqual(store.token, "tok2")
    }

    func testInviteInvalidForgetsCode() async {
        api.setInviteCode("  BETA-1 ")
        StubProtocol.handler = { _ in (403, #"{"detail":{"code":"INVITE_INVALID","message":"쓸 수 없는 초대 코드예요."}}"#, [:]) }
        do {
            _ = try await api.blockAuthor("post_a")
            XCTFail()
        } catch let e as APIError {
            XCTAssertTrue(e.needsInvite)
            XCTAssertEqual(e.message, "쓸 수 없는 초대 코드예요.")
        } catch { XCTFail("\(error)") }
        let body = try? JSONSerialization.jsonObject(with: StubProtocol.requests[0].httpBody ?? Data()) as? [String: String]
        XCTAssertEqual(body?["invite_code"], "BETA-1")
        XCTAssertNil(store.inviteCode)
    }

    func testModerationAndRateLimit() async {
        store.token = "t"
        StubProtocol.handler = { _ in (400, #"{"detail":{"code":"CONTENT_REJECTED","reason":"personal_info","message":"개인정보는 올릴 수 없어요."}}"#, [:]) }
        do { _ = try await api.createStar("010"); XCTFail() } catch let e as APIError {
            XCTAssertEqual(e.reason, .personalInfo)
        } catch { XCTFail() }
        StubProtocol.handler = { _ in (429, #"{"detail":"요청이 너무 많아요."}"#, ["Retry-After": "12"]) }
        do { _ = try await api.recommend("a"); XCTFail() } catch let e as APIError {
            XCTAssertEqual(e.retryAfterSeconds, 12)
        } catch { XCTFail() }
    }

    func testIdsEscapedInPath() async throws {
        StubProtocol.handler = { _ in (200, self.starJSON, [:]) }
        _ = try await api.star("a/../admin")
        XCTAssertEqual(StubProtocol.requests[0].url?.absoluteString, "https://api.test/api/v1/posts/a%2F..%2Fadmin")
    }

    func testBlocks() async throws {
        store.token = "t"
        StubProtocol.handler = { req in
            switch (req.httpMethod ?? "", req.url!.path) {
            case ("POST", "/api/v1/posts/post_a/block"): return (200, #"{"success":true,"blocked_count":1}"#, [:])
            case ("GET", "/api/v1/blocks"): return (200, #"{"blocked_count":1}"#, [:])
            case ("DELETE", "/api/v1/blocks"): return (200, #"{"cleared":1}"#, [:])
            default: return (404, "{}", [:])
            }
        }
        let blocked = try await api.blockAuthor("post_a")
        XCTAssertEqual(blocked.blockedCount, 1)
        let summary = try await api.blockSummary()
        XCTAssertEqual(summary.blockedCount, 1)
        let cleared = try await api.clearBlocks()
        XCTAssertEqual(cleared.cleared, 1)
    }
}
