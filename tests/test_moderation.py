"""
글 모더레이션 테스트

- 개인정보(전화번호·주민등록번호·이메일)는 막고, 날짜·숫자는 통과
- 금칙어(저장소)는 띄어쓰기·기호를 끼워 넣어도 걸리고, 꺼진 금칙어는 안 걸림
- 금칙어 캐시: 버전 값이 바뀌거나 시간이 지나면 다시 읽고, 저장소 장애 때는 마지막 목록 사용
- 자해·자살 관련 글은 막지 않고 도움 안내(109)를 함께 돌려줌
- 분류 모델(교체 가능): 막을 카테고리, 도움 안내, 호출 실패 시 동작, http 계약
"""

import json

import fakeredis
import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.main import app
from app.services.blocklist_store import SqliteBlocklistStore
from app.services.moderation import (
    BLOCKLIST_VERSION_KEY,
    REASON_BLOCKED_WORD,
    REASON_PERSONAL_INFO,
    REASON_UNAVAILABLE,
    REASON_UNSAFE,
    BlocklistCache,
    BlocklistUnavailable,
    Moderator,
    get_moderator,
    normalize,
)
from app.services.moderation_providers import (
    HttpModerationProvider,
    ProviderError,
    build_provider,
)


def _settings(**overrides) -> Settings:
    base = get_settings().model_dump()
    base.update(overrides)
    return Settings(**base)


class FakeProvider:
    """분류 모델 대체: 정해진 카테고리를 돌려주거나 실패합니다."""

    name = "fake"

    def __init__(self, flagged=(), error=None):
        self.flagged = set(flagged)
        self.error = error
        self.calls = []

    async def classify(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return set(self.flagged)


class BrokenStore:
    async def active_words(self):
        raise RuntimeError("db down")


@pytest.fixture
def use_moderator():
    """API 테스트에서 검사기를 바꿔 끼웁니다."""

    def _use(moderator: Moderator):
        app.dependency_overrides[get_moderator] = lambda: moderator

    yield _use
    app.dependency_overrides.pop(get_moderator, None)


@pytest.fixture
def words_store():
    store = SqliteBlocklistStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def fake_redis():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def _check(moderator, text, store, redis_client):
    return await moderator.check(text, blocklist_store=store, redis_client=redis_client)


def _post(client, auth, content):
    return client.post("/api/v1/posts/", json={"content": content}, headers=auth)


class TestPersonalInfo:
    @pytest.mark.parametrize(
        "content",
        [
            "연락 주세요 010-1234-5678",
            "01012345678 로 문자",
            "+82 10 1234 5678",
            "회사 번호 02-123-4567",
            "031 1234 5678 으로",
            "주민번호 900101-1234567",
            "메일은 someone@example.com",
        ],
    )
    def test_rejected(self, client, auth, sync_redis, content):
        response = _post(client, auth, content)
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert detail["code"] == "CONTENT_REJECTED"
        assert detail["reason"] == REASON_PERSONAL_INFO
        assert "개인정보" in detail["message"]
        # 거절된 별은 저장되지 않습니다.
        assert sync_redis.zcard("posts:active") == 0

    @pytest.mark.parametrize(
        "content",
        [
            "2026년 12월 18일 오늘",
            "시험 점수 100점, 3등",
            "버스 1234번 탔어요",
            "20261218 기록",
            "@친구 안녕",
        ],
    )
    def test_ordinary_numbers_pass(self, client, auth, content):
        assert _post(client, auth, content).status_code == 201

    def test_can_be_turned_off(self):
        moderator = Moderator(_settings(moderation_block_personal_info=False), provider=None)
        assert moderator.check_local("010-1234-5678").allowed


class TestBlocklist:
    @pytest.fixture
    async def store(self, words_store):
        await words_store.create_word("나쁜말", "나쁜말", "", True, "t")
        await words_store.create_word("BadWord", "badword", "", True, "t")
        await words_store.create_word("꺼둔말", "꺼둔말", "", False, "t")
        return words_store

    @pytest.mark.parametrize("content", ["이건 나쁜말이야", "나 쁜.말", "나-쁜~말", "BAD word!"])
    async def test_rejects_with_spacing_tricks(self, store, fake_redis, content):
        result = await _check(Moderator(get_settings(), provider=None), content, store, fake_redis)
        assert not result.allowed
        assert result.reason == REASON_BLOCKED_WORD

    async def test_inactive_word_passes(self, store, fake_redis):
        result = await _check(Moderator(get_settings(), provider=None), "꺼둔말", store, fake_redis)
        assert result.allowed

    def test_check_local_takes_normalized_list(self):
        moderator = Moderator(get_settings(), provider=None)
        assert not moderator.check_local("나 쁜 말", ["나쁜말"]).allowed
        assert moderator.check_local("나 쁜 말").allowed

    def test_api_rejects(self, client, auth, admin):
        assert (
            client.post("/api/v1/admin/blocked-words", json={"word": "나쁜 말"}, headers=admin)
        ).status_code == 201
        response = _post(client, auth, "이건 나쁜말이야")
        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == REASON_BLOCKED_WORD

    def test_empty_by_default(self, client, auth):
        assert _post(client, auth, "아무 말").status_code == 201

    def test_normalize(self):
        assert normalize("Ａ ｂ.C 가 나") == "abc가나"


class TestBlocklistCache:
    async def test_reloads_when_version_changes(self, words_store, fake_redis):
        cache = BlocklistCache(refresh_seconds=3600)
        assert await cache.get(words_store, fake_redis) == ()
        await words_store.create_word("새말", "새말", "", True, "t")
        # 버전이 그대로면 캐시를 씁니다.
        assert await cache.get(words_store, fake_redis) == ()
        await fake_redis.incr(BLOCKLIST_VERSION_KEY)
        assert await cache.get(words_store, fake_redis) == ("새말",)

    async def test_reloads_after_refresh_seconds(self, words_store, fake_redis):
        now = [0.0]
        cache = BlocklistCache(refresh_seconds=60, clock=lambda: now[0])
        await cache.get(words_store, fake_redis)
        await words_store.create_word("새말", "새말", "", True, "t")
        now[0] = 59
        assert await cache.get(words_store, fake_redis) == ()
        now[0] = 61
        assert await cache.get(words_store, fake_redis) == ("새말",)

    async def test_invalidate(self, words_store, fake_redis):
        cache = BlocklistCache(refresh_seconds=3600)
        await cache.get(words_store, fake_redis)
        await words_store.create_word("새말", "새말", "", True, "t")
        cache.invalidate()
        assert await cache.get(words_store, fake_redis) == ("새말",)

    async def test_keeps_last_list_when_store_fails(self, words_store, fake_redis):
        cache = BlocklistCache(refresh_seconds=3600)
        await words_store.create_word("새말", "새말", "", True, "t")
        assert await cache.get(words_store, fake_redis) == ("새말",)
        await fake_redis.incr(BLOCKLIST_VERSION_KEY)
        assert await cache.get(BrokenStore(), fake_redis) == ("새말",)

    async def test_raises_when_never_loaded(self, fake_redis):
        with pytest.raises(BlocklistUnavailable):
            await BlocklistCache(refresh_seconds=60).get(BrokenStore(), fake_redis)

    async def test_store_down_fails_open_by_default(self, fake_redis):
        moderator = Moderator(get_settings(), provider=None)
        assert (await _check(moderator, "안녕", BrokenStore(), fake_redis)).allowed

    async def test_store_down_can_fail_closed(self, fake_redis):
        moderator = Moderator(_settings(moderation_fail_closed=True), provider=None)
        result = await _check(moderator, "안녕", BrokenStore(), fake_redis)
        assert result.reason == REASON_UNAVAILABLE


class TestSupportNotice:
    @pytest.mark.parametrize("content", ["요즘 너무 힘들어서 죽고 싶어", "자해를 멈추고 싶어요"])
    def test_allowed_with_support(self, client, auth, content):
        response = _post(client, auth, content)
        assert response.status_code == 201
        support = response.json()["support"]
        assert support["phone"] == "109"
        assert "109" in support["message"]

    def test_ordinary_post_has_no_support(self, client, auth):
        response = _post(client, auth, "오늘 날씨 좋다")
        assert response.status_code == 201
        assert response.json()["support"] is None



class TestProvider:
    async def test_none_by_default(self):
        assert get_settings().moderation_provider == "none"
        assert Moderator(get_settings()).provider is None

    async def test_clean_text_passes(self, words_store, fake_redis):
        fake = FakeProvider()
        result = await _check(Moderator(get_settings(), provider=fake), "안녕", words_store, fake_redis)
        assert result.allowed and result.support is None
        assert fake.calls == ["안녕"]

    @pytest.mark.parametrize(
        "category", ["sexual/minors", "hate/threatening", "self-harm/instructions", "sexual"]
    )
    async def test_blocked_categories(self, words_store, fake_redis, category):
        moderator = Moderator(get_settings(), provider=FakeProvider({category}))
        result = await _check(moderator, "...", words_store, fake_redis)
        assert not result.allowed
        assert result.reason == REASON_UNSAFE

    async def test_unlisted_category_passes(self, words_store, fake_redis):
        # 기본 목록에 없는 harassment(일반 욕설 등)는 통과시키고 신고로 다룹니다.
        moderator = Moderator(get_settings(), provider=FakeProvider({"harassment"}))
        assert (await _check(moderator, "...", words_store, fake_redis)).allowed

    async def test_self_harm_gets_support(self, words_store, fake_redis):
        moderator = Moderator(get_settings(), provider=FakeProvider({"self-harm/intent"}))
        result = await _check(moderator, "...", words_store, fake_redis)
        assert result.allowed
        assert result.support is not None and result.support.phone == "109"

    async def test_local_check_runs_first(self, words_store, fake_redis):
        fake = FakeProvider()
        moderator = Moderator(get_settings(), provider=fake)
        result = await _check(moderator, "010-1234-5678", words_store, fake_redis)
        assert result.reason == REASON_PERSONAL_INFO
        assert fake.calls == []  # 서버 안 검사에서 걸리면 모델을 부르지 않음

    async def test_failure_fails_open_by_default(self, words_store, fake_redis):
        moderator = Moderator(get_settings(), provider=FakeProvider(error=ProviderError("x")))
        assert (await _check(moderator, "안녕", words_store, fake_redis)).allowed

    async def test_failure_can_fail_closed(self, words_store, fake_redis):
        moderator = Moderator(
            _settings(moderation_fail_closed=True), provider=FakeProvider(error=ProviderError("x"))
        )
        result = await _check(moderator, "안녕", words_store, fake_redis)
        assert not result.allowed and result.reason == REASON_UNAVAILABLE

    def test_api_unavailable_is_503(self, client, auth, use_moderator):
        use_moderator(
            Moderator(
                _settings(moderation_fail_closed=True),
                provider=FakeProvider(error=ProviderError("x")),
            )
        )
        response = _post(client, auth, "안녕")
        assert response.status_code == 503
        assert response.json()["detail"]["reason"] == REASON_UNAVAILABLE

    def test_api_unsafe_is_400(self, client, auth, use_moderator):
        use_moderator(Moderator(get_settings(), provider=FakeProvider({"violence/graphic"})))
        response = _post(client, auth, "...")
        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == REASON_UNSAFE


class TestProviderSettings:
    def test_legacy_local_means_none(self):
        assert _settings(moderation_provider="local").moderation_provider == "none"

    def test_openai_is_gone(self):
        with pytest.raises(ValidationError, match="OpenAI 글 검사는 빠졌어요"):
            _settings(moderation_provider="openai")

    def test_http_needs_url(self):
        with pytest.raises(RuntimeError):
            build_provider(_settings(moderation_provider="http", moderation_http_url=None))

    def test_http_built(self):
        provider = build_provider(
            _settings(moderation_provider="http", moderation_http_url="http://127.0.0.1:9000/x")
        )
        assert isinstance(provider, HttpModerationProvider)


class TestHttpProvider:
    @staticmethod
    def _provider(handler, token=None):
        return HttpModerationProvider(
            "http://classifier.local/moderate", token=token, transport=httpx.MockTransport(handler)
        )

    async def test_contract(self):
        seen = {}

        def handler(request: httpx.Request):
            seen["body"] = request.read().decode()
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"categories": ["hate", " self-harm "]})

        result = await self._provider(handler, token="secret").classify("글 내용")
        assert result == {"hate", "self-harm"}
        assert json.loads(seen["body"]) == {"input": "글 내용"}
        assert seen["auth"] == "Bearer secret"

    async def test_no_token_header(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"categories": []})

        assert await self._provider(handler).classify("x") == set()
        assert seen["auth"] is None

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(500, json={}),
            httpx.Response(200, json={"labels": []}),
            httpx.Response(200, json={"categories": [1]}),
            httpx.Response(200, text="not json"),
        ],
    )
    async def test_bad_responses_raise(self, response):
        with pytest.raises(ProviderError):
            await self._provider(lambda request: response).classify("x")

    async def test_network_error_raises(self):
        def handler(request):
            raise httpx.ConnectError("refused")

        with pytest.raises(ProviderError):
            await self._provider(handler).classify("x")
