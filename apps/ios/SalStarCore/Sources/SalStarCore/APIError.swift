import Foundation

/// API 오류. message는 화면에 그대로 보여 줄 수 있는 한국어입니다.
public struct APIError: Error, LocalizedError, Equatable, Sendable {
    public static let inviteRequired = "INVITE_REQUIRED"
    public static let inviteInvalid = "INVITE_INVALID"
    public static let humanCheckRequired = "HUMAN_CHECK_REQUIRED"
    public static let contentRejected = "CONTENT_REJECTED"

    public static let networkMessage = "서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
    public static let humanCheckMessage = "지금은 앱에서 사람 확인을 할 수 없어요. 잠시 후 다시 시도하거나 웹에서 이용해 주세요."

    public var message: String
    /// HTTP 상태 (연결 실패는 0)
    public var status: Int
    public var code: String?
    public var reason: RejectReason?
    public var retryAfterSeconds: Int?

    public var errorDescription: String? { message }
    public var needsInvite: Bool { code == Self.inviteRequired || code == Self.inviteInvalid }
    public var needsHumanCheck: Bool { code == Self.humanCheckRequired }

    public init(message: String, status: Int, code: String? = nil, reason: RejectReason? = nil, retryAfterSeconds: Int? = nil) {
        self.message = message; self.status = status; self.code = code
        self.reason = reason; self.retryAfterSeconds = retryAfterSeconds
    }

    public static func network() -> APIError { APIError(message: networkMessage, status: 0) }

    /// FastAPI 오류 본문에서 사람이 읽을 메시지와 code, reason을 꺼냅니다.
    public static func from(status: Int, body: Data?, retryAfter: String? = nil) -> APIError {
        var message: String?
        var code: String?
        var reason: RejectReason?
        if let body, let root = try? JSONSerialization.jsonObject(with: body) as? [String: Any] {
            switch root["detail"] {
            case let text as String:
                message = text
            case let detail as [String: Any]:
                message = detail["message"] as? String
                code = detail["code"] as? String
                if code == contentRejected { reason = (detail["reason"] as? String).flatMap(RejectReason.init(rawValue:)) }
            case let list as [[String: Any]]:
                message = (list.first?["msg"] as? String)?.replacingOccurrences(of: "Value error, ", with: "")
            default:
                break
            }
            if message == nil { message = root["message"] as? String }
        }
        if code == humanCheckRequired { message = humanCheckMessage }
        let fallback: String
        if status == 429 { fallback = "요청이 너무 많아요. 잠시 후 다시 시도해 주세요." }
        else if status >= 500 { fallback = "서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요." }
        else { fallback = "요청을 처리하지 못했어요." }
        let retry = retryAfter.flatMap { Int($0.trimmingCharacters(in: .whitespaces)) }.flatMap { $0 > 0 ? $0 : nil }
        return APIError(message: message ?? fallback, status: status, code: code, reason: reason, retryAfterSeconds: retry)
    }
}
