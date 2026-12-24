package app.salstar.core

/**
 * 익명 토큰과 초대 코드를 기기에 보관하는 곳. 안드로이드는 SharedPreferences, 테스트는 메모리로 구현합니다.
 */
interface TokenStore {
    var token: String?
    var inviteCode: String?
}

class MemoryTokenStore(override var token: String? = null, override var inviteCode: String? = null) : TokenStore
