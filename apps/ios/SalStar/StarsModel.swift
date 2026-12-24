import Foundation
import Observation
import SalStarCore

/// 화면 상태와 동작 (안드로이드의 StarsViewModel과 같은 역할)
@MainActor
@Observable
final class StarsModel {
    var stars: [LiveStar] = []
    var now = Date()
    var loading = true
    var error: String?
    var selected: LiveStar?
    var busy = false
    var notice: String?
    var invitePrompt: String?
    var support: SupportNotice?
    var blockedCount: Int?

    let api: SalStarAPI
    private let stream: StarStream
    private var liveTask: Task<Void, Never>?
    private var tickTask: Task<Void, Never>?
    private var afterInvite: (() -> Void)?

    init(api: SalStarAPI, stream: StarStream) {
        self.api = api
        self.stream = stream
    }

    static func live() -> StarsModel {
        let base = Bundle.main.object(forInfoDictionaryKey: "SalStarAPIBaseURL") as? String ?? "https://salstar.app"
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
        let api = SalStarAPI(baseURL: URL(string: base)!, store: KeychainTokenStore(), userAgent: "SalStar-iOS/\(version)")
        return StarsModel(api: api, stream: StarStream(api: api))
    }

    // MARK: 목록과 실시간

    func refresh() {
        Task {
            loading = stars.isEmpty
            error = nil
            do {
                async let active = api.activeStars()
                async let permanent = api.permanentStars()
                let lists = try await [permanent.posts, active.posts]
                stars = LiveStars.from(lists, fetchedAt: Date())
            } catch let e as APIError {
                error = e.message
            } catch {}
            loading = false
        }
    }

    /// 화면이 보일 때만 실시간 스트림을 붙입니다.
    func startLive() {
        if liveTask == nil {
            liveTask = Task { [weak self] in
                guard let stream = self?.stream else { return }
                for await event in stream.events() {
                    guard let self else { return }
                    if event == .resync { self.refresh() }
                    self.stars = LiveStars.apply(self.stars, event, now: Date())
                    if let sel = self.selected, let fresh = self.stars.first(where: { $0.id == sel.id }) { self.selected = fresh }
                }
            }
        }
        if tickTask == nil {
            tickTask = Task { [weak self] in
                while !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                    guard let self else { return }
                    self.now = Date()
                    self.stars = LiveStars.dropFaded(self.stars, now: self.now)
                }
            }
        }
    }

    func stopLive() {
        liveTask?.cancel(); liveTask = nil
        tickTask?.cancel(); tickTask = nil
    }

    private func restartLive() { stopLive(); startLive() }

    // MARK: 별 열기

    func select(_ live: LiveStar) {
        selected = live
        openStar(live.id)
    }

    /// 상세를 불러옵니다. 토큰이 있으면 1인 1회 조회로 셉니다. 공유 링크로 열 때도 씁니다.
    func openStar(_ id: String) {
        Task {
            do {
                let star = try await api.star(id)
                selected = LiveStar(star: star, fetchedAt: Date())
            } catch let e as APIError {
                notice = e.status == 404 ? "이미 사라진 별이에요." : e.message
                if e.status == 404 { selected = nil }
            } catch {}
        }
    }

    // MARK: 반응

    func recommend(_ star: Star) {
        act {
            let r = try await self.api.recommend(star.id)
            self.update(star.id) { s in
                s.recommendations = r.recommendations
                s.score = r.score
                s.brightness = r.brightness
                s.ttlSeconds = r.ttlSeconds
                if r.isPermanent { s.status = .permanent }
            }
            return r.message ?? "공감했어요. 별의 수명이 늘었어요."
        }
    }

    func report(_ star: Star) {
        act { try await self.api.report(star.id).message ?? "신고했어요. 운영자가 살펴볼게요." }
    }

    /// 이 별을 쓴 사람의 별을 앞으로 보지 않습니다.
    func block(_ star: Star) {
        act {
            let r = try await self.api.blockAuthor(star.id)
            self.selected = nil
            self.stars = LiveStars.remove(self.stars, id: star.id)
            self.blockedCount = r.blockedCount
            self.refresh()
            self.restartLive()
            return r.message ?? "이 사람의 별은 이제 보이지 않아요."
        }
    }

    func create(_ content: String, onDone: @escaping () -> Void) {
        act {
            let created = try await self.api.createStar(content)
            self.stars = LiveStars.apply(self.stars, .born(created.star), now: Date())
            self.support = created.support
            onDone()
            return "별을 띄웠어요. 관심을 받으면 오래 남아요."
        }
    }

    // MARK: 초대 코드

    func submitInvite(_ code: String) {
        api.setInviteCode(code)
        invitePrompt = nil
        let retry = afterInvite
        afterInvite = nil
        retry?()
    }

    func dismissInvite() {
        afterInvite = nil
        invitePrompt = nil
    }

    // MARK: 설정

    func loadBlockSummary() {
        guard api.hasToken else { blockedCount = 0; return }
        Task { if let s = try? await api.blockSummary() { blockedCount = s.blockedCount } }
    }

    func clearBlocks() {
        act {
            let r = try await self.api.clearBlocks()
            self.blockedCount = 0
            self.refresh()
            self.restartLive()
            return r.cleared > 0 ? "차단을 모두 풀었어요." : "차단한 사람이 없어요."
        }
    }

    func resetIdentity() {
        api.resetIdentity()
        blockedCount = 0
        notice = "이 기기의 익명 ID를 새로 시작했어요."
        refresh()
        restartLive()
    }

    // MARK: 내부

    private func update(_ id: String, _ change: (inout Star) -> Void) {
        let now = Date()
        stars = stars.map { live in
            guard live.id == id else { return live }
            var s = live.star; change(&s); return LiveStar(star: s, fetchedAt: now)
        }
        if var sel = selected, sel.id == id { change(&sel.star); sel.fetchedAt = now; selected = sel }
    }

    /// 토큰이 필요한 동작을 하고 결과 안내를 띄웁니다. 초대 코드가 필요하면 물은 뒤 다시 합니다.
    private func act(_ work: @escaping @MainActor () async throws -> String) {
        guard !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                notice = try await work()
            } catch let e as APIError {
                if e.needsInvite {
                    afterInvite = { [weak self] in self?.act(work) }
                    invitePrompt = e.message
                } else if let wait = e.retryAfterSeconds {
                    notice = "\(e.message) (\(wait)초 뒤에 다시 해 주세요)"
                } else {
                    notice = e.message
                }
            } catch {
                notice = APIError.networkMessage
            }
        }
    }
}
