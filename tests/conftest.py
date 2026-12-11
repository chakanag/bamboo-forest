"""
테스트 공통 설정

- 실제 Redis 대신 fakeredis(Lua 지원)를 테스트마다 새로 만들어 주입합니다.
  → 로컬에 Redis를 띄우지 않아도 되고, 테스트끼리 데이터가 섞이지 않습니다.
- OpenAI 클라이언트는 가짜로 바꿔서 실제 API를 호출하지 않습니다 (비용·네트워크 없음).
- 비즈니스 설정값은 .env와 상관없이 고정합니다.
"""

import os

# app 모듈을 import 하기 전에 설정을 고정해야 합니다 (get_settings는 캐시됨).
_TEST_ENV = {
    "SUPABASE_URL": "http://localhost:54321",
    "SUPABASE_KEY": "test-key",
    "OPENAI_API_KEY": "test-key",
    "DEBUG": "true",
    "POST_DEFAULT_TTL": "600",
    "RECOMMENDATION_EXTENSION_TTL": "300",
    "RECOMMENDATION_EXTENSION_THRESHOLD": "100",
    "REPORT_BLIND_THRESHOLD": "50",
    "LOG_LEVEL": "WARNING",
}
os.environ.update(_TEST_ENV)

from types import SimpleNamespace  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_redis  # noqa: E402
from app.main import app  # noqa: E402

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
def client(fake_server):
    # TestClient는 요청마다 이벤트 루프가 달라질 수 있어, 요청마다 같은 가짜 서버에
    # 붙는 새 클라이언트를 만들어 줍니다 (실제 앱의 연결 풀과 같은 역할).
    async def _override_get_redis():
        return fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)

    app.dependency_overrides[get_redis] = _override_get_redis
    # lifespan(정리 작업 루프)은 띄우지 않습니다: with 블록 없이 사용
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()
