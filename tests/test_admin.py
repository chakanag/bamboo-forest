"""
관리자 기능 테스트

- 관리자 로그인: 비밀번호, 운영자 이름, 꺼진 상태(503), 로그인 시도 제한
- 관리자 세션 토큰: 없음·위조·만료·익명 토큰·비밀번호 변경 후 거절
- 금칙어 관리: 추가·목록·검색·수정·켜기/끄기·삭제, 중복·짧은 말 거절
- 변경 이력: 누가 무엇을 바꿨는지 남고, 삭제해도 남음
- 글 검사 반영: 바꾸면 다음 글부터 바로 적용 (버전 값 증가)
"""

import pytest

from app.core import admin as admin_auth
from app.core.config import get_settings
from app.services.blocklist_store import DuplicateWordError, SupabaseBlocklistStore
from app.services.moderation import BLOCKLIST_VERSION_KEY, REASON_BLOCKED_WORD
from tests.conftest import ADMIN_PASSWORD

WORDS = "/api/v1/admin/blocked-words"


@pytest.fixture
def settings_patch(monkeypatch):
    """캐시된 설정 객체의 값을 테스트 동안만 바꿉니다."""

    def _patch(**values):
        for key, value in values.items():
            monkeypatch.setattr(get_settings(), key, value)

    return _patch


def _add(client, admin, word, **extra):
    return client.post(WORDS, json={"word": word, **extra}, headers=admin)


def _post(client, auth, content):
    return client.post("/api/v1/posts/", json={"content": content}, headers=auth)


class TestLogin:
    def test_success(self, client):
        response = client.post(
            "/api/v1/admin/session", json={"password": ADMIN_PASSWORD, "name": "  민지 "}
        )
        assert response.status_code == 201
        body = response.json()
        assert body["name"] == "민지"
        assert body["token"].startswith("adm1.")
        assert body["expires_at"]

    def test_default_name(self, client):
        response = client.post("/api/v1/admin/session", json={"password": ADMIN_PASSWORD})
        assert response.json()["name"] == "관리자"

    def test_wrong_password(self, client):
        response = client.post("/api/v1/admin/session", json={"password": "wrong-password!!"})
        assert response.status_code == 401
        assert "token" not in response.text

    @pytest.mark.parametrize("name", ["<script>", "a" * 31, "이름\n줄바꿈"])
    def test_bad_name(self, client, name):
        response = client.post(
            "/api/v1/admin/session", json={"password": ADMIN_PASSWORD, "name": name}
        )
        assert response.status_code == 422

    @pytest.mark.parametrize("password", [None, "", "short-pw"])
    def test_disabled_without_strong_password(self, client, settings_patch, password):
        settings_patch(admin_password=password)
        response = client.post("/api/v1/admin/session", json={"password": "short-pw"})
        assert response.status_code == 503
        assert client.get(WORDS).status_code == 503

    def test_rate_limited(self, client, settings_patch):
        settings_patch(rate_limit_admin_login_per_hour=2)
        for _ in range(2):
            client.post("/api/v1/admin/session", json={"password": "wrong-password!!"})
        response = client.post("/api/v1/admin/session", json={"password": ADMIN_PASSWORD})
        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) > 0

    def test_session_info(self, client, admin):
        response = client.get("/api/v1/admin/session", headers=admin)
        assert response.status_code == 200
        assert response.json()["name"] == "운영자"
        assert "token" not in response.json()


class TestAdminToken:
    def test_missing(self, client):
        assert client.get(WORDS).status_code == 401

    def test_tampered(self, client, admin):
        token = admin["Authorization"].removeprefix("Bearer ")
        head, signature = token.rsplit(".", 1)
        forged = f"{head}.{'A' * len(signature)}"
        assert client.get(WORDS, headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    def test_name_cannot_be_swapped(self, client, admin):
        token = admin["Authorization"].removeprefix("Bearer ")
        parts = token.split(".")
        parts[2] = admin_auth._b64("다른사람".encode())
        forged = ".".join(parts)
        assert client.get(WORDS, headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    def test_expired(self, client):
        token, _ = admin_auth.issue_admin_token("운영자", now=0)
        assert client.get(WORDS, headers={"Authorization": f"Bearer {token}"}).status_code == 401

    def test_anonymous_token_is_not_admin(self, client, auth):
        assert client.get(WORDS, headers=auth).status_code == 401

    def test_password_change_ends_sessions(self, client, admin, settings_patch):
        assert client.get(WORDS, headers=admin).status_code == 200
        settings_patch(admin_password="a-brand-new-admin-password")
        assert client.get(WORDS, headers=admin).status_code == 401

    def test_verify_round_trip(self):
        token, expires_at = admin_auth.issue_admin_token("운영자 1")
        session = admin_auth.verify_admin_token(token)
        assert session.name == "운영자 1" and session.expires_at == expires_at
        assert admin_auth.verify_admin_token("adm1.1.2.3") is None
        assert admin_auth.verify_admin_token(None) is None


class TestBlockedWords:
    def test_create(self, client, admin):
        response = _add(client, admin, "  나쁜 말! ", note=" 욕설 ")
        assert response.status_code == 201
        body = response.json()
        assert body["word"] == "나쁜 말!"
        assert body["normalized"] == "나쁜말"
        assert body["note"] == "욕설"
        assert body["active"] is True
        assert body["created_by"] == body["updated_by"] == "운영자"

    @pytest.mark.parametrize("variant", ["나쁜말", "나 쁜 말", "나.쁜.말"])
    def test_duplicate_after_normalizing(self, client, admin, variant):
        assert _add(client, admin, "나쁜 말").status_code == 201
        response = _add(client, admin, variant)
        assert response.status_code == 409
        assert "이미" in response.json()["detail"]

    @pytest.mark.parametrize("word", ["가", "!!", "a."])
    def test_too_short(self, client, admin, word):
        response = _add(client, admin, word)
        assert response.status_code == 422
        assert "두 글자" in response.json()["detail"]

    @pytest.mark.parametrize("payload", [{"word": "   "}, {"word": "가" * 101}, {}])
    def test_invalid(self, client, admin, payload):
        assert client.post(WORDS, json=payload, headers=admin).status_code == 422

    def test_list_search_filter_paging(self, client, admin):
        for word in ["사과말", "바나나말", "사과껍질"]:
            _add(client, admin, word)
        _add(client, admin, "꺼진사과", active=False)

        everything = client.get(WORDS, headers=admin).json()
        assert everything["total"] == 4
        assert [w["word"] for w in everything["words"]][0] == "꺼진사과"  # 최근 것부터

        found = client.get(WORDS, params={"q": "사과"}, headers=admin).json()
        assert found["total"] == 3
        active = client.get(WORDS, params={"q": "사과", "active": True}, headers=admin).json()
        assert {w["word"] for w in active["words"]} == {"사과말", "사과껍질"}

        page2 = client.get(WORDS, params={"page": 2, "per_page": 3}, headers=admin).json()
        assert page2["total"] == 4 and len(page2["words"]) == 1

    def test_search_treats_wildcards_literally(self, client, admin):
        _add(client, admin, "백퍼센트")
        assert client.get(WORDS, params={"q": "%"}, headers=admin).json()["total"] == 0
        assert client.get(WORDS, params={"q": "_"}, headers=admin).json()["total"] == 0

    def test_update(self, client, admin):
        word_id = _add(client, admin, "나쁜말").json()["id"]
        response = client.patch(
            f"{WORDS}/{word_id}", json={"word": "더 나쁜 말", "note": "바꿈"}, headers=admin
        )
        assert response.status_code == 200
        body = response.json()
        assert body["word"] == "더 나쁜 말" and body["normalized"] == "더나쁜말"
        assert body["note"] == "바꿈" and body["active"] is True

        off = client.patch(f"{WORDS}/{word_id}", json={"active": False}, headers=admin)
        assert off.json()["active"] is False and off.json()["word"] == "더 나쁜 말"

    def test_update_duplicate_and_missing(self, client, admin):
        _add(client, admin, "첫째말")
        second = _add(client, admin, "둘째말").json()["id"]
        assert (
            client.patch(f"{WORDS}/{second}", json={"word": "첫 째 말"}, headers=admin).status_code
            == 409
        )
        assert client.patch(f"{WORDS}/9999", json={"active": False}, headers=admin).status_code == 404
        assert client.patch(f"{WORDS}/{second}", json={"word": "!"}, headers=admin).status_code == 422

    def test_delete(self, client, admin):
        word_id = _add(client, admin, "나쁜말").json()["id"]
        assert client.delete(f"{WORDS}/{word_id}", headers=admin).status_code == 204
        assert client.delete(f"{WORDS}/{word_id}", headers=admin).status_code == 404
        assert client.get(WORDS, headers=admin).json()["total"] == 0

    def test_writes_need_admin(self, client, auth):
        assert client.post(WORDS, json={"word": "나쁜말"}, headers=auth).status_code == 401
        assert client.patch(f"{WORDS}/1", json={"active": False}).status_code == 401
        assert client.delete(f"{WORDS}/1").status_code == 401
        assert client.get(f"{WORDS}/history").status_code == 401


class TestHistory:
    def test_records_who_changed_what(self, client, admin):
        word_id = _add(client, admin, "나쁜말", note="처음").json()["id"]
        client.patch(f"{WORDS}/{word_id}", json={"active": False}, headers=admin)
        client.patch(f"{WORDS}/{word_id}", json={"active": False}, headers=admin)  # 바뀐 것 없음
        client.delete(f"{WORDS}/{word_id}", headers=admin)

        history = client.get(f"{WORDS}/history", headers=admin).json()
        assert history["total"] == 3
        deleted, updated, created = history["events"]
        assert [e["action"] for e in history["events"]] == ["delete", "update", "create"]
        assert all(e["actor"] == "운영자" and e["word_id"] == word_id for e in history["events"])
        assert created["before"] is None
        assert created["after"] == {"word": "나쁜말", "active": True, "note": "처음"}
        assert updated["before"]["active"] is True and updated["after"]["active"] is False
        assert deleted["before"]["word"] == "나쁜말" and deleted["after"] is None

    def test_filter_by_word(self, client, admin):
        first = _add(client, admin, "첫째말").json()["id"]
        _add(client, admin, "둘째말")
        history = client.get(f"{WORDS}/history", params={"word_id": first}, headers=admin).json()
        assert history["total"] == 1 and history["events"][0]["word_id"] == first


class TestAppliesToPosts:
    def test_add_disable_delete(self, client, admin, auth, sync_redis):
        assert _post(client, auth, "이건 나쁜 말이야").status_code == 201

        word_id = _add(client, admin, "나쁜말").json()["id"]
        rejected = _post(client, auth, "이건 나.쁜.말이야")
        assert rejected.status_code == 400
        assert rejected.json()["detail"]["reason"] == REASON_BLOCKED_WORD

        client.patch(f"{WORDS}/{word_id}", json={"active": False}, headers=admin)
        assert _post(client, auth, "이건 나쁜 말이야").status_code == 201

        client.patch(f"{WORDS}/{word_id}", json={"active": True}, headers=admin)
        assert _post(client, auth, "이건 나쁜 말이야").status_code == 400

        client.delete(f"{WORDS}/{word_id}", headers=admin)
        assert _post(client, auth, "이건 나쁜 말이야").status_code == 201

        # 다른 API 프로세스에 알리는 버전 값이 바뀔 때마다 올라갑니다.
        assert int(sync_redis.get(BLOCKLIST_VERSION_KEY)) == 4


class FakeSupabase:
    """supabase-py 클라이언트 대체: rpc 호출만 기록합니다."""

    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        outer = self

        class _Req:
            def execute(self):
                if outer.error:
                    raise outer.error
                return type("Res", (), {"data": outer.data})()

        return _Req()


class TestSupabaseStore:
    async def test_create_calls_function(self):
        row = {"id": 1, "word": "나쁜말"}
        fake = FakeSupabase(data=[row])
        store = SupabaseBlocklistStore(fake)
        assert await store.create_word("나쁜말", "나쁜말", "", True, "운영자") == row
        assert fake.calls == [
            (
                "admin_create_blocked_word",
                {
                    "p_word": "나쁜말",
                    "p_normalized": "나쁜말",
                    "p_note": "",
                    "p_active": True,
                    "p_actor": "운영자",
                },
            )
        ]

    async def test_duplicate_maps_to_error(self):
        error = Exception({"code": "23505", "message": "duplicate key"})
        store = SupabaseBlocklistStore(FakeSupabase(error=error))
        with pytest.raises(DuplicateWordError):
            await store.create_word("나쁜말", "나쁜말", "", True, "운영자")

    async def test_update_sends_only_changes(self):
        fake = FakeSupabase(data=[])
        store = SupabaseBlocklistStore(fake)
        assert await store.update_word(3, {"active": False}, "운영자") is None
        name, params = fake.calls[0]
        assert name == "admin_update_blocked_word"
        assert params["p_active"] is False and params["p_word"] is None and params["p_id"] == 3

    async def test_delete(self):
        store = SupabaseBlocklistStore(FakeSupabase(data=True))
        assert await store.delete_word(3, "운영자") is True
