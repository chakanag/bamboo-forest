"""
테스트 공통 설정

- 실제 Redis 대신 fakeredis(Lua 지원)를 테스트마다 새로 만들어 주입합니다.
  → 로컬에 Redis를 띄우지 않아도 되고, 테스트끼리 데이터가 섞이지 않습니다.
- OpenAI 클라이언트는 가짜로 바꿔서 실제 API를 호출하지 않습니다 (비용·네트워크 없음).
- 글 모더레이션은 서버 안 검사만 씁니다 (분류 모델은 가짜로 따로 시험).
- 영원히 남는 별 저장소, 금칙어 저장소, 베타 저장소(초대 코드·의견), 계정 저장소는 테스트마다
  새 메모리 SQLite를 씁니다 (Supabase 없음).
- 관리자 비밀번호는 테스트용 값으로 고정합니다 (ADMIN_PASSWORD).
- 비즈니스 설정값은 .env와 상관없이 고정합니다. 속도 제한은 크게 열어 두고,
  속도 제한 테스트에서만 낮춥니다. 네트워크(IP)당 반응 상한도 그 테스트에서만 켭니다.
"""

import os

# app 모듈을 import 하기 전에 설정을 고정해야 합니다 (get_settings는 캐시됨).
_TEST_ENV = {
    "SUPABASE_URL": "http://localhost:54321",
    "SUPABASE_KEY": "test-key",
    "OPENAI_API_KEY": "test-key",
    "DEBUG": "true",
    "ANON_TOKEN_SECRET": "test-secret",
    "STAR_STORE_BACKEND": "sqlite",
    "STAR_STORE_SQLITE_PATH": ":memory:",
    "POST_DEFAULT_TTL": "600",
    "STAR_VIEW_POINTS": "1",
    "STAR_RECOMMEND_POINTS": "5",
    "STAR_SECONDS_PER_POINT": "60",
    "STAR_MAX_TTL": "86400",
    "STAR_PERMANENT_SCORE": "100",
    "REPORT_BLIND_THRESHOLD": "50",
    "RATE_LIMIT_TOKEN_PER_HOUR": "100000",
    "RATE_LIMIT_TOKEN_PER_DAY": "100000",
    "RATE_LIMIT_POST_PER_MINUTE": "100000",
    "RATE_LIMIT_POST_PER_HOUR": "100000",
    "RATE_LIMIT_POST_IP_PER_MINUTE": "100000",
    "RATE_LIMIT_REACTION_PER_MINUTE": "100000",
    "RATE_LIMIT_STREAM_PER_MINUTE": "100000",
    # 테스트 클라이언트는 모두 같은 IP라서 네트워크당 반응 상한은 꺼 두고, 그 테스트에서만 켭니다.
    "REACTION_IP_LIMIT_VIEW": "0",
    "REACTION_IP_LIMIT_RECOMMEND": "0",
    "REACTION_IP_LIMIT_REPORT": "0",
    "REACTION_IP_LIMIT_REPLY": "0",
    "RATE_LIMIT_SUGGEST_IP_PER_MINUTE": "100000",
    "RATE_LIMIT_REPLY_PER_MINUTE": "100000",
    "RATE_LIMIT_REPLY_PER_HOUR": "100000",
    "RATE_LIMIT_REPLY_IP_PER_MINUTE": "100000",
    "REPLY_MAX_PER_STAR": "50",
    "STAR_REPLY_POINTS": "3",
    "STAR_REPLY_LIKE_POINTS": "1",
    "SYSTEM_MIN_PLANETS": "3",
    "SYSTEM_KEEPER_REPLIES": "2",
    "GALAXY_MIN_SYSTEMS": "3",
    "GALAXY_MAX_LINKS_PER_STAR": "6",
    "MODERATION_PROVIDER": "none",
    "ADMIN_PASSWORD": "test-admin-password",
    "ADMIN_SESSION_TTL": "43200",
    "RATE_LIMIT_ADMIN_LOGIN_PER_HOUR": "100000",
    "MODERATION_FAIL_CLOSED": "false",
    "SSE_HEARTBEAT_SECONDS": "15",
    "LOG_LEVEL": "WARNING",
    "BETA_INVITE_REQUIRED": "false",
    "BETA_STORE_SQLITE_PATH": ":memory:",
    "ACCOUNT_STORE_SQLITE_PATH": ":memory:",
    "ACCOUNTS_OPEN_ON": "",
    "ACCOUNT_SESSION_DAYS": "180",
    "ACCOUNT_REAUTH_SECONDS": "600",
    "PASSKEY_RP_ID": "salstar.test",
    "PASSKEY_ORIGINS": "https://salstar.test",
    "RATE_LIMIT_SIGNUP_IP_PER_DAY": "100000",
    "RATE_LIMIT_LOGIN_IP_PER_10MIN": "100000",
    "RATE_LIMIT_RECOVERY_IP_PER_HOUR": "100000",
    "RATE_LIMIT_MY_STARS_PER_MINUTE": "100000",
    "RATE_LIMIT_FEEDBACK_PER_HOUR": "100000",
    "RATE_LIMIT_FEEDBACK_IP_PER_HOUR": "100000",
}
os.environ.update(_TEST_ENV)

from types import SimpleNamespace  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.deps import (  # noqa: E402
    get_account_store,
    get_beta_store,
    get_blocklist_store,
    get_star_store,
)
from app.core.config import get_redis  # noqa: E402
from app.main import app  # noqa: E402
from app.services.account_store import SqliteAccountStore  # noqa: E402
from app.services.beta_store import SqliteBetaStore  # noqa: E402
from app.services.blocklist_store import SqliteBlocklistStore  # noqa: E402
from app.services.moderation import get_moderator  # noqa: E402
from app.services.star_store import SqliteStarStore  # noqa: E402

ADMIN_PASSWORD = _TEST_ENV["ADMIN_PASSWORD"]

FAKE_AI_REPLY = '["일상", "감성"]'


class _FakeCompletions:
    def __init__(self, owner):
        self.owner = owner

    async def create(self, **kwargs):
        self.owner.calls.append(kwargs)
        message = SimpleNamespace(content=self.owner.reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeOpenAI:
    """AsyncOpenAI 대체: 정해진 답을 돌려주고 호출 내역만 기록"""

    reply = FAKE_AI_REPLY
    calls: list = []

    def __init__(self, *args, **kwargs):
        self.chat = SimpleNamespace(completions=_FakeCompletions(FakeOpenAI))


@pytest.fixture(autouse=True)
def fake_openai(monkeypatch):
    FakeOpenAI.reply = FAKE_AI_REPLY
    FakeOpenAI.calls = []
    monkeypatch.setattr("app.services.ai_service.AsyncOpenAI", FakeOpenAI)
    return FakeOpenAI


@pytest.fixture
def fake_server():
    """테스트마다 비어 있는 가짜 Redis 서버"""
    return fakeredis.FakeServer()


@pytest.fixture
def redis_client(fake_server):
    """서비스 단위 비동기 테스트용 클라이언트"""
    return fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)


@pytest.fixture
def sync_redis(fake_server):
    """API 테스트 안에서 데이터를 직접 확인·조작할 때 쓰는 동기 클라이언트"""
    return fakeredis.FakeRedis(server=fake_server, decode_responses=True)


@pytest.fixture
def star_store():
    """테스트마다 비어 있는 영구 저장소 (메모리 SQLite)"""
    store = SqliteStarStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def blocklist_store():
    """테스트마다 비어 있는 금칙어 저장소 (메모리 SQLite)"""
    store = SqliteBlocklistStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def beta_store():
    """테스트마다 비어 있는 베타 저장소 (초대 코드·의견, 메모리 SQLite)"""
    store = SqliteBetaStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def account_store():
    """테스트마다 비어 있는 계정 저장소 (메모리 SQLite)"""
    store = SqliteAccountStore(":memory:")
    yield store
    store.close()


@pytest.fixture(autouse=True)
def fresh_moderator():
    """검사기(금칙어 캐시 포함)는 프로세스당 하나라서 테스트마다 새로 만듭니다."""
    get_moderator.cache_clear()
    yield
    get_moderator.cache_clear()


@pytest.fixture
def client(fake_server, star_store, blocklist_store, beta_store, account_store):
    # TestClient는 요청마다 이벤트 루프가 달라질 수 있어, 요청마다 같은 가짜 서버에
    # 붙는 새 클라이언트를 만들어 줍니다 (실제 앱의 연결 풀과 같은 역할).
    async def _override_get_redis():
        return fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)

    app.dependency_overrides[get_redis] = _override_get_redis
    app.dependency_overrides[get_star_store] = lambda: star_store
    app.dependency_overrides[get_blocklist_store] = lambda: blocklist_store
    app.dependency_overrides[get_beta_store] = lambda: beta_store
    app.dependency_overrides[get_account_store] = lambda: account_store
    # lifespan(정리 작업 루프)은 띄우지 않습니다: with 블록 없이 사용
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def new_user(client):
    """새 익명 사용자를 만들어 Authorization 헤더를 돌려주는 함수"""

    def _new_user() -> dict:
        response = client.post("/api/v1/auth/anonymous")
        assert response.status_code == 201, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}

    return _new_user


@pytest.fixture
def auth(new_user):
    """테스트 기본 익명 사용자 한 명의 헤더"""
    return new_user()


@pytest.fixture
def admin(client):
    """관리자로 로그인해 Authorization 헤더를 돌려줍니다."""
    response = client.post(
        "/api/v1/admin/session", json={"password": ADMIN_PASSWORD, "name": "운영자"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}
