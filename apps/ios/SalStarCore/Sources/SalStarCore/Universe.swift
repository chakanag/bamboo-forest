import Foundation

/// 별 하나를 우주 어디에 그릴지 정합니다. 웹(web/src/lib/stars.ts)·안드로이드와 같은 계산이라
/// 같은 별은 어디서 봐도 같은 자리에 뜹니다.
public enum Universe {
    /// 문자열 → 32비트 해시 (FNV-1a, UTF-16 코드 단위 기준. JS charCodeAt과 같음)
    public static func hashString(_ s: String) -> UInt32 {
        var h: UInt32 = 0x811c9dc5
        for unit in s.utf16 {
            h ^= UInt32(unit)
            h = h &* 0x01000193
        }
        return h
    }

    /// 시드 하나로 0~1 난수를 계속 뽑는 작은 생성기 (mulberry32)
    public static func seededRandom(_ seed: UInt32) -> () -> Double {
        var a = seed
        return {
            a = a &+ 0x6d2b79f5
            var t = a
            t = (t ^ (t >> 15)) &* (t | 1)
            t ^= t &+ ((t ^ (t >> 7)) &* (t | 61))
            return Double(t ^ (t >> 14)) / 4294967296.0
        }
    }

    public struct Point: Equatable, Sendable {
        public var x: Double
        public var y: Double
        public init(x: Double, y: Double) { self.x = x; self.y = y }
    }

    /// 우주 안의 자리 (0~1). 영원히 남는 별은 가운데 띠에 모여 별자리가 됩니다.
    public static func position(_ star: Star) -> Point {
        let rand = seededRandom(hashString(star.id))
        if star.status == .permanent {
            let x = 0.08 + rand() * 0.84
            return Point(x: x, y: 0.35 + rand() * 0.3)
        }
        let x = 0.05 + rand() * 0.9
        return Point(x: x, y: 0.12 + rand() * 0.78)
    }

    /// 별 수에 맞춘 우주 넓이 (화면의 몇 배인지)
    public static func worldScale(_ count: Int) -> Double {
        switch count {
        case ...40: return 1
        case ...160: return 1.5
        case ...400: return 2
        default: return 2.5
        }
    }

    /// 영원히 남는 별끼리 가까운 별과 이은 별자리 선 (각 별에서 가장 가까운 1개)
    public static func constellationEdges(_ points: [(String, Point)]) -> [(String, String)] {
        var seen = Set<String>()
        var out: [(String, String)] = []
        for (aId, a) in points {
            var best: (String, Double)?
            for (bId, b) in points where bId != aId {
                let d = (a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y)
                if best == nil || d < best!.1 { best = (bId, d) }
            }
            if let best {
                let bId = best.0
                let pair = aId < bId ? (aId, bId) : (bId, aId)
                if seen.insert("\(pair.0)|\(pair.1)").inserted { out.append(pair) }
            }
        }
        return out
    }
}

/// 공유 링크 https://salstar.app/star/{id}
public enum StarLinks {
    public static let host = "salstar.app"

    public static func starURL(_ id: String, base: String = "https://salstar.app") -> URL {
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "/?#")
        let escaped = id.addingPercentEncoding(withAllowedCharacters: allowed) ?? id
        let trimmed = base.hasSuffix("/") ? String(base.dropLast()) : base
        return URL(string: "\(trimmed)/star/\(escaped)")!
    }

    /// 공유 링크에서 별 id를 꺼냅니다. 다른 주소면 nil.
    public static func parse(_ url: URL?) -> String? {
        guard let url, url.scheme == "https", let h = url.host?.lowercased(), h == host || h == "www.\(host)" else { return nil }
        let parts = url.pathComponents.filter { $0 != "/" }
        guard parts.count == 2, parts[0] == "star" else { return nil }
        let id = parts[1]
        guard !id.isEmpty, id.count <= 64,
              id.unicodeScalars.allSatisfy({ CharacterSet.alphanumerics.contains($0) && $0.isASCII || $0 == "_" || $0 == "-" })
        else { return nil }
        return id
    }
}
