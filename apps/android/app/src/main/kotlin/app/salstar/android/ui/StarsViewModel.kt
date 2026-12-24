package app.salstar.android.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.salstar.android.SalStarApplication
import app.salstar.core.ApiError
import app.salstar.core.LiveStar
import app.salstar.core.LiveStars
import app.salstar.core.SalStarApi
import app.salstar.core.Star
import app.salstar.core.StarEvent
import app.salstar.core.StarStream
import app.salstar.core.SupportNotice
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** 화면 상태 하나에 모든 것을 담습니다. */
data class UiState(
    val stars: List<LiveStar> = emptyList(),
    val nowMillis: Long = System.currentTimeMillis(),
    val loading: Boolean = true,
    val error: String? = null,
    /** 열어 본 별 (상세) */
    val selected: LiveStar? = null,
    val busy: Boolean = false,
    /** 잠깐 보여 줄 안내 */
    val notice: String? = null,
    /** 초대 코드를 물어야 할 때의 안내 문구 */
    val invitePrompt: String? = null,
    /** 자해·자살 관련 글을 띄운 뒤 보여 줄 도움 안내 */
    val support: SupportNotice? = null,
    val blockedCount: Int? = null,
    /** 이용약관·운영정책에 동의했는지. 동의해야 별을 띄울 수 있어요 (스토어 정책). */
    val termsAccepted: Boolean = false,
)

class StarsViewModel(
    private val api: SalStarApi,
    private val stream: StarStream,
    private val prefs: android.content.SharedPreferences,
) : ViewModel() {
    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    private var liveJob: Job? = null
    /** 초대 코드를 받은 뒤 다시 할 일 */
    private var afterInvite: (() -> Unit)? = null

    init {
        _state.update { it.copy(termsAccepted = prefs.getInt(KEY_TERMS, 0) >= TERMS_VERSION) }
        refresh()
        viewModelScope.launch {
            while (isActive) {
                delay(1_000)
                val now = System.currentTimeMillis()
                _state.update { it.copy(nowMillis = now, stars = LiveStars.dropFaded(it.stars, now)) }
            }
        }
    }

    fun refresh() {
        viewModelScope.launch {
            _state.update { it.copy(loading = it.stars.isEmpty(), error = null) }
            try {
                val active = async { api.activeStars().posts }
                val permanent = async { api.permanentStars().posts }
                val stars = LiveStars.from(listOf(permanent.await(), active.await()), System.currentTimeMillis())
                _state.update { it.copy(stars = stars, loading = false) }
            } catch (e: ApiError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /** 화면이 보일 때만 실시간 스트림을 붙입니다 (배터리·서버 연결 수를 아끼려고). */
    fun startLive() {
        if (liveJob?.isActive == true) return
        liveJob = viewModelScope.launch {
            stream.events().collect { event ->
                if (event == StarEvent.Resync) refresh()
                val now = System.currentTimeMillis()
                _state.update { s ->
                    val stars = LiveStars.apply(s.stars, event, now)
                    val selected = s.selected?.let { sel -> stars.firstOrNull { it.id == sel.id } ?: sel }
                    s.copy(stars = stars, selected = selected)
                }
            }
        }
    }

    fun stopLive() {
        liveJob?.cancel()
        liveJob = null
    }

    // ---- 별 열기 ----

    fun select(live: LiveStar) {
        _state.update { it.copy(selected = live) }
        openStar(live.id)
    }

    /** 상세를 불러옵니다. 토큰이 있으면 1인 1회 조회로 셉니다. 공유 링크로 열 때도 씁니다. */
    fun openStar(id: String) {
        viewModelScope.launch {
            try {
                val star = api.star(id)
                _state.update { it.copy(selected = LiveStar(star, System.currentTimeMillis())) }
            } catch (e: ApiError) {
                val message = if (e.status == 404) "이미 사라진 별이에요." else e.message
                _state.update { it.copy(notice = message, selected = if (e.status == 404) null else it.selected) }
            }
        }
    }

    fun closeStar() = _state.update { it.copy(selected = null) }

    // ---- 반응 ----

    fun recommend(star: Star) = act {
        val r = api.recommend(star.id)
        updateStar(star.id) {
            it.copy(
                recommendations = r.recommendations,
                score = r.score,
                brightness = r.brightness,
                ttlSeconds = r.ttlSeconds,
                status = if (r.isPermanent) app.salstar.core.StarStatus.PERMANENT else it.status,
            )
        }
        r.message ?: "공감했어요. 별의 수명이 늘었어요."
    }

    fun report(star: Star) = act {
        val r = api.report(star.id)
        r.message ?: "신고했어요. 운영자가 살펴볼게요."
    }

    /** 이 별을 쓴 사람의 별을 앞으로 보지 않습니다. 화면에서는 이 별을 바로 지우고 목록을 다시 받습니다. */
    fun block(star: Star) = act {
        val r = api.blockAuthor(star.id)
        _state.update { it.copy(selected = null, stars = LiveStars.remove(it.stars, star.id), blockedCount = r.blockedCount) }
        refresh()
        // 스트림을 새 토큰·차단 목록으로 다시 붙입니다.
        stopLive(); startLive()
        r.message ?: "이 사람의 별은 이제 보이지 않아요."
    }

    fun create(content: String, onDone: () -> Unit) = act {
        val created = api.createStar(content)
        val now = System.currentTimeMillis()
        _state.update {
            it.copy(
                stars = LiveStars.apply(it.stars, StarEvent.Born(created.toStar()), now),
                support = created.support,
            )
        }
        onDone()
        "별을 띄웠어요. 관심을 받으면 오래 남아요."
    }

    // ---- 초대 코드 ----

    fun submitInvite(code: String) {
        api.setInviteCode(code)
        _state.update { it.copy(invitePrompt = null) }
        val retry = afterInvite
        afterInvite = null
        retry?.invoke()
    }

    fun dismissInvite() {
        afterInvite = null
        _state.update { it.copy(invitePrompt = null) }
    }

    // ---- 설정 ----

    fun loadBlockSummary() {
        if (!api.hasToken) {
            _state.update { it.copy(blockedCount = 0) }
            return
        }
        viewModelScope.launch {
            runCatching { api.blockSummary() }.onSuccess { s -> _state.update { it.copy(blockedCount = s.blockedCount) } }
        }
    }

    fun clearBlocks() = act {
        val r = api.clearBlocks()
        _state.update { it.copy(blockedCount = 0) }
        refresh()
        stopLive(); startLive()
        if (r.cleared > 0) "차단을 모두 풀었어요." else "차단한 사람이 없어요."
    }

    fun resetIdentity() {
        api.resetIdentity()
        _state.update { it.copy(blockedCount = 0, notice = "이 기기의 익명 ID를 새로 시작했어요.") }
        refresh()
        stopLive(); startLive()
    }

    fun acceptTerms() {
        prefs.edit().putInt(KEY_TERMS, TERMS_VERSION).apply()
        _state.update { it.copy(termsAccepted = true) }
    }

    fun dismissNotice() = _state.update { it.copy(notice = null) }
    fun dismissSupport() = _state.update { it.copy(support = null) }

    // ---- 내부 ----

    private fun updateStar(id: String, change: (Star) -> Star) {
        val now = System.currentTimeMillis()
        _state.update { s ->
            val stars = s.stars.map { if (it.id == id) LiveStar(change(it.star), now) else it }
            val selected = s.selected?.let { if (it.id == id) LiveStar(change(it.star), now) else it }
            s.copy(stars = stars, selected = selected)
        }
    }

    /** 토큰이 필요한 동작을 하고, 결과 안내를 띄웁니다. 초대 코드가 필요하면 물은 뒤 다시 합니다. */
    private fun act(block: suspend () -> String) {
        if (_state.value.busy) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            try {
                val message = block()
                _state.update { it.copy(busy = false, notice = message) }
            } catch (e: ApiError) {
                if (e.needsInvite) {
                    afterInvite = { act(block) }
                    _state.update { it.copy(busy = false, invitePrompt = e.message) }
                } else {
                    val message = e.retryAfterSeconds?.let { "${e.message} (${it}초 뒤에 다시 해 주세요)" } ?: e.message
                    _state.update { it.copy(busy = false, notice = message) }
                }
            }
        }
    }

    companion object {
        /** 약관이 크게 바뀌면 올려서 다시 동의를 받습니다. */
        const val TERMS_VERSION = 1
        private const val KEY_TERMS = "terms_accepted_version"

        fun factory(app: SalStarApplication): ViewModelProvider.Factory = viewModelFactory {
            initializer {
                StarsViewModel(app.api, app.stream, app.getSharedPreferences("salstar", android.content.Context.MODE_PRIVATE))
            }
        }
    }
}
