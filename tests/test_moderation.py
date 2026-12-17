"""
글 모더레이션 테스트

- 개인정보(전화번호·주민등록번호·이메일)는 막고, 날짜·숫자는 통과
- 금칙어는 띄어쓰기·기호를 끼워 넣어도 걸림
- 자해·자살 관련 글은 막지 않고 도움 안내(109)를 함께 돌려줌
- OpenAI moderation(선택): 막을 카테고리, 도움 안내, 호출 실패 시 동작
"""

from types import SimpleNamespace

import pytest
from openai.types.moderation import Categories

from app.core.config import Settings, get_settings
from app.main import app
from app.services.moderation import (
    REASON_BLOCKED_WORD,
    REASON_PERSONAL_INFO,
    REASON_UNAVAILABLE,
    REASON_UNSAFE,
    Moderator,
    get_moderator,
    normalize,
    openai_category_names,
)

ALL_FALSE = {
    "harassment": False,
    "harassment/threatening": False,
    "hate": False,
    "hate/threatening": False,
    "illicit": False,
    "illicit/violent": False,
    "self-harm": False,
    "self-harm/instructions": False,
    "self-harm/intent": False,
    "sexual": False,
    "sexual/minors": False,
    "violence": False,
    "violence/graphic": False,
}


def _settings(**overrides) -> Settings:
    base = get_settings().model_dump()
    base.update(overrides)
    return Settings(**base)


class FakeModerations:
    def __init__(self, flagged=(), error=None):
        self.flagged = set(flagged)
        self.error = error
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        categories = Categories.model_validate(
            {k: (k in self.flagged) for k in ALL_FALSE}
        )
        return SimpleNamespace(
            results=[SimpleNamespace(flagged=bool(self.flagged), categories=categories)]
        )


def _openai_moderator(flagged=(), error=None, **overrides):
    fake = FakeModerations(flagged, error)
    client = SimpleNamespace(moderations=fake)
    moderator = Moderator(_settings(moderation_provider="openai", **overrides), client=client)
    return moderator, fake


@pytest.fixture
def use_moderator():
    """API 테스트에서 검사기를 바꿔 끼웁니다."""

    def _use(moderator: Moderator):
        app.dependency_overrides[get_moderator] = lambda: moderator

    yield _use
    app.dependency_overrides.pop(get_moderator, None)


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
        moderator = Moderator(_settings(moderation_block_personal_info=False))
        assert moderator.check_local("010-1234-5678").allowed


class TestBlocklist:
    @pytest.fixture
    def moderator(self, tmp_path):
        words = tmp_path / "words.txt"
        words.write_text("# 주석\n나쁜말\n\nBadWord  # 영어도\n", encoding="utf-8")
        return Moderator(_settings(moderation_blocklist_path=str(words)))

    def test_loads_and_normalizes(self, moderator):
        assert moderator.blocklist == ("나쁜말", "badword")

    @pytest.mark.parametrize("content", ["이건 나쁜말이야", "나 쁜.말", "나-쁜~말", "BAD word!"])
    def test_rejects_with_spacing_tricks(self, moderator, content):
        result = moderator.check_local(content)
        assert not result.allowed
        assert result.reason == REASON_BLOCKED_WORD

    def test_api_rejects(self, client, auth, moderator, use_moderator):
        use_moderator(moderator)
        response = _post(client, auth, "나쁜 말")
        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == REASON_BLOCKED_WORD

    def test_missing_file_means_no_words(self):
        moderator = Moderator(_settings(moderation_blocklist_path="/nonexistent/words.txt"))
        assert moderator.blocklist == ()
        assert moderator.check_local("아무 말").allowed

    def test_default_file_loads(self):
        # 기본 파일은 주석만 있어 비어 있습니다 (어떤 말을 막을지는 운영 방침).
        assert Moderator(_settings(moderation_blocklist_path=None)).blocklist == ()

    def test_normalize(self):
        assert normalize("Ａ ｂ.C 가 나") == "abc가나"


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


class TestOpenAIModeration:
    async def test_not_called_when_local(self):
        fake_client = SimpleNamespace(moderations=FakeModerations())
        moderator = Moderator(_settings(moderation_provider="local"), client=fake_client)
        assert (await moderator.check("안녕")).allowed
        assert fake_client.moderations.calls == []

    async def test_clean_text_passes(self):
        moderator, fake = _openai_moderator()
        result = await moderator.check("안녕")
        assert result.allowed and result.support is None
        assert fake.calls[0]["model"] == "omni-moderation-latest"
        assert fake.calls[0]["input"] == "안녕"

    @pytest.mark.parametrize(
        "category", ["sexual/minors", "hate/threatening", "self-harm/instructions", "sexual"]
    )
    async def test_blocked_categories(self, category):
        moderator, _ = _openai_moderator(flagged={category})
        result = await moderator.check("...")
        assert not result.allowed
        assert result.reason == REASON_UNSAFE

    async def test_unlisted_category_passes(self):
        # 기본 목록에 없는 harassment(일반 욕설 등)는 통과시키고 신고로 다룹니다.
        moderator, _ = _openai_moderator(flagged={"harassment"})
        assert (await moderator.check("...")).allowed

    async def test_self_harm_gets_support(self):
        moderator, _ = _openai_moderator(flagged={"self-harm/intent", "self-harm"})
        result = await moderator.check("...")
        assert result.allowed
        assert result.support is not None and result.support.phone == "109"

    async def test_local_check_runs_first(self):
        moderator, fake = _openai_moderator()
        result = await moderator.check("010-1234-5678")
        assert result.reason == REASON_PERSONAL_INFO
        assert fake.calls == []  # 비용 드는 호출을 하지 않음

    async def test_failure_fails_open_by_default(self):
        moderator, _ = _openai_moderator(error=RuntimeError("down"))
        assert (await moderator.check("안녕")).allowed

    async def test_failure_can_fail_closed(self):
        moderator, _ = _openai_moderator(error=RuntimeError("down"), moderation_fail_closed=True)
        result = await moderator.check("안녕")
        assert not result.allowed and result.reason == REASON_UNAVAILABLE

    def test_api_unavailable_is_503(self, client, auth, use_moderator):
        moderator, _ = _openai_moderator(error=RuntimeError("down"), moderation_fail_closed=True)
        use_moderator(moderator)
        response = _post(client, auth, "안녕")
        assert response.status_code == 503
        assert response.json()["detail"]["reason"] == REASON_UNAVAILABLE

    def test_api_unsafe_is_400(self, client, auth, use_moderator):
        moderator, _ = _openai_moderator(flagged={"violence/graphic"})
        use_moderator(moderator)
        response = _post(client, auth, "...")
        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == REASON_UNSAFE

    def test_category_names_from_sdk_model(self):
        categories = Categories.model_validate(
            {**ALL_FALSE, "self-harm/intent": True, "hate": True}
        )
        assert openai_category_names(categories) == {"self-harm/intent", "hate"}
        assert openai_category_names({"self_harm_intent": True, "hate": False}) == {
            "self-harm/intent"
        }
