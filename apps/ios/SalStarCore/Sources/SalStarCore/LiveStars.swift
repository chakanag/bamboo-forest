import Foundation

/// 화면에서 쓰는 별: 받은 시각을 같이 들고 다니며 남은 수명을 계산합니다.
public struct LiveStar: Equatable, Identifiable, Sendable {
    public var star: Star
    public var fetchedAt: Date

    public init(star: Star, fetchedAt: Date) { self.star = star; self.fetchedAt = fetchedAt }

    public var id: String { star.id }
    public var isPermanent: Bool { star.status == .permanent }

    /// 지금 남은 수명(초). 영원히 남는 별은 nil.
    public func remainingSeconds(at now: Date) -> Int? {
        if isPermanent { return nil }
        let elapsed = Int(now.timeIntervalSince(fetchedAt))
        return max(0, star.ttlSeconds - elapsed)
    }

    /// 별의 반지름(pt). 밝을수록 커집니다. (web/src/lib/stars.ts와 같음)
    public var radius: Double { isPermanent ? 5 : 2.8 + min(1, max(0, star.brightness)) * 3.2 }

    /// 기본 불투명도. 사라질 때가 가까울수록 흐려집니다.
    public func alpha(at now: Date) -> Double {
        switch star.status {
        case .permanent: return 1
        case .blinded: return 0.25
        default: return 0.2 + 0.8 * min(1, Double(remainingSeconds(at: now) ?? 0) / 120)
        }
    }
}

/// 별 목록을 다루는 순수 함수들 (웹의 events.ts·stars.ts와 같은 규칙)
public enum LiveStars {
    /// 서버 응답 별들을 받은 시각과 묶습니다. 같은 id는 하나만, 사라진 별은 뺍니다.
    public static func from(_ lists: [[Star]], fetchedAt: Date) -> [LiveStar] {
        var order: [String] = []
        var byId: [String: LiveStar] = [:]
        for list in lists {
            for s in list where s.status != .expired {
                if byId[s.id] == nil { order.append(s.id) }
                byId[s.id] = LiveStar(star: s, fetchedAt: fetchedAt)
            }
        }
        return order.compactMap { byId[$0] }
    }

    /// 이벤트를 반영한 새 목록
    public static func apply(_ stars: [LiveStar], _ event: StarEvent, now: Date) -> [LiveStar] {
        switch event {
        case .born(let star), .permanent(let star):
            return upsert(stars, LiveStar(star: star, fetchedAt: now))
        case .updated(let u):
            guard let i = stars.firstIndex(where: { $0.id == u.id }) else { return stars }
            var next = stars
            var s = next[i].star
            if let v = u.views { s.views = v }
            if let v = u.recommendations { s.recommendations = v }
            if let v = u.reports { s.reports = v }
            if let v = u.score { s.score = v }
            if let v = u.brightness { s.brightness = v }
            if let v = u.ttlSeconds { s.ttlSeconds = v }
            if let v = u.tags { s.tags = v }
            if let v = u.planets { s.planets = v }
            next[i] = LiveStar(star: s, fetchedAt: u.ttlSeconds != nil ? now : next[i].fetchedAt)
            return next
        case .blinded(let id), .faded(let id):
            return remove(stars, id: id)
        case .resync, .ready:
            return stars
        }
    }

    /// 수명이 다한 별을 뺍니다.
    public static func dropFaded(_ stars: [LiveStar], now: Date) -> [LiveStar] {
        stars.filter { $0.isPermanent || ($0.remainingSeconds(at: now) ?? 1) > 0 }
    }

    public static func remove(_ stars: [LiveStar], id: String) -> [LiveStar] {
        stars.filter { $0.id != id }
    }

    private static func upsert(_ stars: [LiveStar], _ live: LiveStar) -> [LiveStar] {
        var next = stars
        if let i = next.firstIndex(where: { $0.id == live.id }) { next[i] = live } else { next.append(live) }
        return next
    }
}

/// 남은 시간을 짧은 한국어로: "9분 12초", "2시간 3분", "곧 사라져요". nil은 영원히 남는 별.
public func formatRemaining(_ seconds: Int?) -> String {
    guard let seconds else { return "영원히 남아요" }
    if seconds <= 0 { return "사라졌어요" }
    if seconds < 10 { return "곧 사라져요" }
    let h = seconds / 3600, m = (seconds % 3600) / 60, s = seconds % 60
    if h > 0 { return m > 0 ? "\(h)시간 \(m)분" : "\(h)시간" }
    if m > 0 { return s > 0 ? "\(m)분 \(s)초" : "\(m)분" }
    return "\(s)초"
}
