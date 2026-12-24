import Foundation

/// 실시간 별 이벤트 (서버의 GET /api/v1/stream, app/services/events.py와 맞춥니다)
public enum StarEvent: Equatable, Sendable {
    public struct Update: Equatable, Sendable {
        public var id: String
        public var views: Int?
        public var recommendations: Int?
        public var reports: Int?
        public var score: Int?
        public var brightness: Double?
        public var ttlSeconds: Int?
        public var tags: [String]?
        public var planets: Int?
    }

    case born(Star)
    case permanent(Star)
    /// 바뀐 값만 들어 있습니다.
    case updated(Update)
    case blinded(String)
    case faded(String)
    /// 놓친 이벤트가 있을 수 있어요. 목록을 다시 불러옵니다.
    case resync
    case ready

    /// SSE 메시지 하나를 이벤트로 읽습니다. 모르는 종류나 깨진 data는 nil.
    public static func parse(type: String, data: String) -> StarEvent? {
        if type == "resync" { return .resync }
        if type == "ready" { return .ready }
        guard let raw = data.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: raw) as? [String: Any],
              let id = obj["id"] as? String else { return nil }
        switch type {
        case "star.born": return (try? JSONDecoder().decode(Star.self, from: raw)).map { .born($0) }
        case "star.permanent": return (try? JSONDecoder().decode(Star.self, from: raw)).map { .permanent($0) }
        case "star.updated":
            return .updated(Update(
                id: id,
                views: obj["views"] as? Int,
                recommendations: obj["recommendations"] as? Int,
                reports: obj["reports"] as? Int,
                score: obj["score"] as? Int,
                brightness: (obj["brightness"] as? NSNumber)?.doubleValue,
                ttlSeconds: obj["ttl_seconds"] as? Int,
                tags: obj["tags"] as? [String],
                planets: obj["planets"] as? Int
            ))
        case "star.blinded": return .blinded(id)
        case "star.faded": return .faded(id)
        default: return nil
        }
    }
}

/// SSE 본문을 한 줄씩 받아 (event, data) 묶음으로 만드는 파서
public struct SSEParser {
    private var event = "message"
    private var data = ""
    private var hasData = false

    public init() {}

    /// 한 줄을 넣고, 메시지가 끝났으면 (event, data)를 돌려줍니다.
    public mutating func feed(_ line: String) -> (String, String)? {
        if line.isEmpty {
            defer { event = "message"; data = ""; hasData = false }
            return hasData ? (event, data) : nil
        }
        if line.hasPrefix(":") { return nil }
        let field: String
        var value: String
        if let colon = line.firstIndex(of: ":") {
            field = String(line[..<colon])
            value = String(line[line.index(after: colon)...])
            if value.hasPrefix(" ") { value.removeFirst() }
        } else {
            field = line; value = ""
        }
        switch field {
        case "event": event = value
        case "data":
            if hasData { data += "\n" }
            data += value
            hasData = true
        default: break
        }
        return nil
    }
}

/// 실시간 별 스트림. 끊기면 잠시 기다렸다 다시 붙고, 다시 붙을 때마다 resync를 냅니다.
public struct StarStream: Sendable {
    let api: SalStarAPI
    let session: URLSession
    let minBackoff: Double
    let maxBackoff: Double

    public init(api: SalStarAPI, session: URLSession = .shared, minBackoff: Double = 2, maxBackoff: Double = 60) {
        self.api = api; self.session = session; self.minBackoff = minBackoff; self.maxBackoff = maxBackoff
    }

    public func events() -> AsyncStream<StarEvent> {
        AsyncStream { continuation in
            let task = Task {
                var backoff = minBackoff
                var first = true
                while !Task.isCancelled {
                    do {
                        let (bytes, response) = try await session.bytes(for: api.streamRequest())
                        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                            throw APIError.network()
                        }
                        if !first { continuation.yield(.resync) }
                        first = false
                        backoff = minBackoff
                        var parser = SSEParser()
                        // lines는 빈 줄을 건너뛰므로 바이트를 직접 줄로 나눕니다.
                        var buffer = Data()
                        for try await byte in bytes {
                            if byte == UInt8(ascii: "\n") {
                                var line = String(decoding: buffer, as: UTF8.self)
                                if line.hasSuffix("\r") { line.removeLast() }
                                buffer.removeAll(keepingCapacity: true)
                                if let message = parser.feed(line),
                                   let event = StarEvent.parse(type: message.0, data: message.1) {
                                    continuation.yield(event)
                                }
                            } else {
                                buffer.append(byte)
                            }
                        }
                    } catch {
                        // 아래에서 잠시 쉬고 다시 붙습니다.
                    }
                    first = false
                    if Task.isCancelled { break }
                    try? await Task.sleep(nanoseconds: UInt64(backoff * 1_000_000_000))
                    backoff = min(maxBackoff, backoff * 2)
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
