package app.salstar.android.storage

import android.content.SharedPreferences
import androidx.core.content.edit
import app.salstar.core.TokenStore

/**
 * 익명 토큰과 초대 코드를 이 기기의 앱 전용 저장소에 둡니다.
 * 백업·기기 이전에서는 빠집니다 (res/xml/data_extraction_rules.xml).
 */
class PrefsTokenStore(private val prefs: SharedPreferences) : TokenStore {
    override var token: String?
        get() = prefs.getString(KEY_TOKEN, null)
        set(value) = prefs.edit { if (value == null) remove(KEY_TOKEN) else putString(KEY_TOKEN, value) }

    override var inviteCode: String?
        get() = prefs.getString(KEY_INVITE, null)
        set(value) = prefs.edit { if (value == null) remove(KEY_INVITE) else putString(KEY_INVITE, value) }

    private companion object {
        const val KEY_TOKEN = "anon_token"
        const val KEY_INVITE = "invite_code"
    }
}
