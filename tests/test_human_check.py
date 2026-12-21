"""
사람 확인(Cloudflare Turnstile) 테스트

실제 Cloudflare는 부르지 않고 httpx.MockTransport로 siteverify 응답을 흉내 냅니다.
"""

import httpx
import pytest

from app.api.endpoints import auth as auth_endpoint
from app.core.config import Settings
from app.services import human_check
from app.services.human_check import HumanCheckUnavailable, verify_turnstile

SITE_KEY = "1x00000000000000000000AA"
SECRET = "1x0000000000000000000000000000000AA"


def _settings(**overrides) -> Settings:
    base = {
        "openai_api_key": "test",
        "turnstile_site_key": SITE_KEY,
        "turnstile_secret_key": SECRET,
    }
    base.update(overrides)
    return Settings(**base)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _reply(body: dict, status: int = 200):
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(status, json=body)

    return handler, calls


# --- 확인 함수 -------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_always_passes():
    settings = _settings(turnstile_secret_key=None)
    assert settings.turnstile_enabled is False
    result = await verify_turnstile(None, settings)
    assert result.success


@pytest.mark.asyncio
async def test_needs_both_keys():
    assert _settings(turnstile_site_key=None).turnstile_enabled is False
    assert _settings().turnstile_enabled is True


@pytest.mark.asyncio
async def test_success_sends_secret_and_token_but_no_ip():
    handler, calls = _reply({"success": True, "hostname": "salstar.example"})
    async with _client(handler) as client:
        result = await verify_turnstile("tok-123", _settings(), client)
    assert result.success
    assert calls == [{"secret": SECRET, "response": "tok-123"}]  # remoteip는 보내지 않음


@pytest.mark.asyncio
async def test_failure_returns_codes():
    handler, _ = _reply({"success": False, "error-codes": ["timeout-or-duplicate"]})
    async with _client(handler) as client:
        result = await verify_turnstile("used-token", _settings(), client)
    assert not result.success
    assert result.error_codes == ["timeout-or-duplicate"]


@pytest.mark.asyncio
async def test_missing_or_huge_token_is_rejected_without_calling_cloudflare():
    handler, calls = _reply({"success": True})
    async with _client(handler) as client:
        assert not (await verify_turnstile("", _settings(), client)).success
        assert not (await verify_turnstile("x" * 3000, _settings(), client)).success
    assert calls == []


@pytest.mark.asyncio
async def test_hostname_allow_list():
    handler, _ = _reply({"success": True, "hostname": "evil.example"})
    settings = _settings(turnstile_allowed_hostnames="salstar.example, www.salstar.example")
    async with _client(handler) as client:
        result = await verify_turnstile("tok", settings, client)
    assert not result.success
    assert result.error_codes == ["hostname-mismatch"]

    handler, _ = _reply({"success": True, "hostname": "WWW.salstar.example"})
    async with _client(handler) as client:
        assert (await verify_turnstile("tok", settings, client)).success


@pytest.mark.asyncio
async def test_bad_secret_is_server_problem():
    handler, _ = _reply({"success": False, "error-codes": ["invalid-input-secret"]})
    async with _client(handler) as client:
        with pytest.raises(HumanCheckUnavailable):
            await verify_turnstile("tok", _settings(), client)


@pytest.mark.asyncio
async def test_cloudflare_down_or_garbage_is_unavailable():
    handler, _ = _reply({}, status=502)
    async with _client(handler) as client:
        with pytest.raises(HumanCheckUnavailable):
            await verify_turnstile("tok", _settings(), client)

    def boom(request):
        raise httpx.ConnectError("no route")

    async with _client(boom) as client:
        with pytest.raises(HumanCheckUnavailable):
            await verify_turnstile("tok", _settings(), client)

    def not_json(request):
        return httpx.Response(200, text="<html>")

    async with _client(not_json) as client:
        with pytest.raises(HumanCheckUnavailable):
            await verify_turnstile("tok", _settings(), client)


# --- 토큰 발급 API ------------------------------------------------------------


@pytest.fixture
def turnstile_on(monkeypatch):
    """토큰 발급 API에서 사람 확인을 켜고, 확인 결과를 테스트가 정하게 합니다."""
    monkeypatch.setattr(auth_endpoint.settings, "turnstile_site_key", SITE_KEY)
    monkeypatch.setattr(auth_endpoint.settings, "turnstile_secret_key", SECRET)
    state = {"result": human_check.HumanCheckResult(success=True), "calls": []}

    async def fake_verify(token, settings, client=None):
        state["calls"].append(token)
        if isinstance(state["result"], Exception):
            raise state["result"]
        return state["result"]

    monkeypatch.setattr(auth_endpoint, "verify_turnstile", fake_verify)
    return state


def test_token_without_human_check_by_default(client):
    response = client.post("/api/v1/auth/anonymous")
    assert response.status_code == 201
    assert response.json()["token"]


def test_token_needs_check_when_enabled(client, turnstile_on):
    response = client.post("/api/v1/auth/anonymous")
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "HUMAN_CHECK_REQUIRED"
    assert detail["provider"] == "turnstile"
    assert detail["site_key"] == SITE_KEY
    assert turnstile_on["calls"] == []


def test_token_issued_after_check(client, turnstile_on):
    response = client.post("/api/v1/auth/anonymous", json={"turnstile_token": "widget-token"})
    assert response.status_code == 201, response.text
    assert turnstile_on["calls"] == ["widget-token"]
    headers = {"Authorization": f"Bearer {response.json()['token']}"}
    created = client.post("/api/v1/posts/", json={"content": "사람이 띄운 별"}, headers=headers)
    assert created.status_code == 201


def test_failed_check_asks_again(client, turnstile_on):
    turnstile_on["result"] = human_check.HumanCheckResult(
        success=False, error_codes=["timeout-or-duplicate"]
    )
    response = client.post("/api/v1/auth/anonymous", json={"turnstile_token": "old"})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "HUMAN_CHECK_REQUIRED"


def test_cloudflare_unavailable_is_503(client, turnstile_on):
    turnstile_on["result"] = HumanCheckUnavailable("down")
    response = client.post("/api/v1/auth/anonymous", json={"turnstile_token": "tok"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "HUMAN_CHECK_UNAVAILABLE"


def test_prompt_does_not_use_up_rate_limit(client, turnstile_on, monkeypatch):
    monkeypatch.setattr(auth_endpoint.settings, "rate_limit_token_per_hour", 1)
    for _ in range(3):
        assert client.post("/api/v1/auth/anonymous").status_code == 403
    ok = client.post("/api/v1/auth/anonymous", json={"turnstile_token": "tok"})
    assert ok.status_code == 201
    again = client.post("/api/v1/auth/anonymous", json={"turnstile_token": "tok2"})
    assert again.status_code == 429


def test_old_clients_without_body_still_work_when_disabled(client):
    response = client.post("/api/v1/auth/anonymous", content=b"")
    assert response.status_code == 201
