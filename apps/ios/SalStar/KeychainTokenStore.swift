import Foundation
import Security
import SalStarCore

/// 익명 토큰과 초대 코드를 이 기기의 키체인에 둡니다. iCloud로 동기화하거나 다른 기기로 옮기지 않습니다.
final class KeychainTokenStore: TokenStore, @unchecked Sendable {
    private let service = "app.salstar.ios"
    private let lock = NSLock()

    var token: String? {
        get { read("anon_token") }
        set { write("anon_token", newValue) }
    }

    var inviteCode: String? {
        get { read("invite_code") }
        set { write("invite_code", newValue) }
    }

    private func query(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
    }

    private func read(_ account: String) -> String? {
        lock.lock(); defer { lock.unlock() }
        var q = query(account)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private func write(_ account: String, _ value: String?) {
        lock.lock(); defer { lock.unlock() }
        SecItemDelete(query(account) as CFDictionary)
        guard let value else { return }
        var q = query(account)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }
}
