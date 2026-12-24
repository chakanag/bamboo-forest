"""
클로즈드 베타 테스트: 초대 코드, 의견 보내기, 익명 사용 통계, 상태 확인
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.api.endpoints import auth as auth_endpoint
from app.services import metrics
from app.services.beta_store import SqliteBetaStore, normalize_code


@pytest.fixture
def invite_required(monkeypatch):
    monkeypatch.setattr(auth_endpoint.settings, "beta_invite_required", True)


def _make_invite(client, admin, **body) -> dict:
    response = client.post("/api/v1/admin/invites", json=body, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


# 초대 코드 ------------------------------------------------------------------


def test_beta_info_reports_setting(client, monkeypatch):
    assert client.get("/api/v1/auth/beta").json() == {"invite_required": False}
    monkeypatch.setattr(auth_endpoint.settings, "beta_invite_required", True)
    assert client.get("/api/v1/auth/beta").json() == {"invite_required": True}


def test_token_without_invite_is_open_when_beta_off(client):
    assert client.post("/api/v1/auth/anonymous").status_code == 201


def test_token_requires_invite_when_beta_on(client, invite_required):
    response = client.post("/api/v1/auth/anonymous")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INVITE_REQUIRED"


def test_wrong_invite_rejected(client, admin, invite_required):
    _make_invite(client, admin, code="STAR-2026")
    response = client.post("/api/v1/auth/anonymous", json={"invite_code": "NOPE1234"})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "INVITE_INVALID"


def test_invite_code_is_case_and_dash_insensitive(client, admin, invite_required):
    _make_invite(client, admin, code="star-2026")
    response = client.post("/api/v1/auth/anonymous", json={"invite_code": " Star 2026 "})
    assert response.status_code == 201, response.text
    invites = client.get("/api/v1/admin/invites", headers=admin).json()["invites"]
    assert invites[0]["code"] == "STAR2026"
    assert invites[0]["uses"] == 1


def test_invite_max_uses_enforced(client, admin, invite_required):
    invite = _make_invite(client, admin, code="ONLYTWO", max_uses=2)
    for _ in range(2):
        assert client.post("/api/v1/auth/anonymous", json={"invite_code": "ONLYTWO"}).status_code == 201
    third = client.post("/api/v1/auth/anonymous", json={"invite_code": "ONLYTWO"})
    assert third.status_code == 403
    listed = client.get("/api/v1/admin/invites", headers=admin).json()["invites"]
    assert [i["uses"] for i in listed if i["id"] == invite["id"]] == [2]


def test_deactivated_and_expired_invites_rejected(client, admin, invite_required):
    off = _make_invite(client, admin, code="TURNEDOFF")
    client.patch(f"/api/v1/admin/invites/{off['id']}", json={"active": False}, headers=admin)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    _make_invite(client, admin, code="EXPIRED1", expires_at=past)
    for code in ("TURNEDOFF", "EXPIRED1"):
        response = client.post("/api/v1/auth/anonymous", json={"invite_code": code})
        assert response.status_code == 403, code


def test_clear_expiry_reopens_invite(client, admin, invite_required):
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    invite = _make_invite(client, admin, code="AGAIN123", expires_at=past)
    response = client.patch(
        f"/api/v1/admin/invites/{invite['id']}", json={"clear_expires_at": True}, headers=admin
    )
    assert response.json()["expires_at"] is None
    assert client.post("/api/v1/auth/anonymous", json={"invite_code": "AGAIN123"}).status_code == 201


def test_generated_invite_code(client, admin):
    invite = _make_invite(client, admin, note="1차 지인")
    assert len(invite["code"]) == 8
    assert invite["code"] == normalize_code(invite["code"])
    assert invite["note"] == "1차 지인"
    assert invite["active"] is True


def test_duplicate_and_short_invite_codes(client, admin):
    _make_invite(client, admin, code="SAMECODE")
    assert client.post("/api/v1/admin/invites", json={"code": "same-code"}, headers=admin).status_code == 409
    assert client.post("/api/v1/admin/invites", json={"code": "ab"}, headers=admin).status_code == 422


def test_invite_admin_needs_login(client):
    assert client.get("/api/v1/admin/invites").status_code == 401
    assert client.post("/api/v1/admin/invites", json={}).status_code == 401
    assert client.get("/api/v1/admin/feedback").status_code == 401
    assert client.get("/api/v1/admin/metrics").status_code == 401


def test_existing_token_keeps_working_after_beta_on(client, auth, monkeypatch):
    monkeypatch.setattr(auth_endpoint.settings, "beta_invite_required", True)
    response = client.post("/api/v1/posts/", json={"content": "베타 전에 받은 토큰"}, headers=auth)
    assert response.status_code == 201, response.text


def test_wrong_invites_count_toward_token_rate_limit(client, admin, invite_required, monkeypatch):
    monkeypatch.setattr(auth_endpoint.settings, "rate_limit_token_per_hour", 2)
    for _ in range(2):
        client.post("/api/v1/auth/anonymous", json={"invite_code": "GUESS000"})
    assert client.post("/api/v1/auth/anonymous", json={"invite_code": "GUESS000"}).status_code == 429


def test_redeem_is_atomic_under_concurrency():
    store = SqliteBetaStore(":memory:")

    async def run():
        await store.create_invite("RACE", max_uses=3)
        results = await asyncio.gather(*[store.redeem_invite("race") for _ in range(10)])
        return sum(results)

    try:
        assert asyncio.run(run()) == 3
    finally:
        store.close()


# 의견 보내기 -----------------------------------------------------------------


def test_feedback_needs_token(client):
    assert client.post("/api/v1/feedback", json={"message": "안녕"}).status_code == 401


def test_feedback_flow(client, auth, admin):
    response = client.post(
        "/api/v1/feedback",
        json={"kind": "bug", "message": "  별이 안 떠요  ", "page": "https://salstar.app/star/abc?x=1#y"},
        headers=auth,
    )
    assert response.status_code == 201, response.text

    listed = client.get("/api/v1/admin/feedback", headers=admin).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["message"] == "별이 안 떠요"
    assert item["page"] == "/star/abc"
    assert item["kind"] == "bug"
    assert item["status"] == "new"
    # 누가 보냈는지는 남기지 않습니다.
    assert "anon" not in str(item)

    done = client.patch(f"/api/v1/admin/feedback/{item['id']}", json={"status": "done"}, headers=admin)
    assert done.json()["status"] == "done"
    assert client.get("/api/v1/admin/feedback?status=new", headers=admin).json()["total"] == 0

    assert client.delete(f"/api/v1/admin/feedback/{item['id']}", headers=admin).status_code == 204
    assert client.delete(f"/api/v1/admin/feedback/{item['id']}", headers=admin).status_code == 404


def test_feedback_validation(client, auth):
    assert client.post("/api/v1/feedback", json={"message": "   "}, headers=auth).status_code == 422
    assert client.post("/api/v1/feedback", json={"message": "가" * 1001}, headers=auth).status_code == 422
    assert (
        client.post("/api/v1/feedback", json={"message": "좋아요", "kind": "spam"}, headers=auth).status_code
        == 422
    )


def test_feedback_rate_limited(client, auth, monkeypatch):
    from app.api.endpoints import feedback as feedback_endpoint

    monkeypatch.setattr(feedback_endpoint.settings, "rate_limit_feedback_per_hour", 2)
    for _ in range(2):
        assert client.post("/api/v1/feedback", json={"message": "한 번"}, headers=auth).status_code == 201
    assert client.post("/api/v1/feedback", json={"message": "또"}, headers=auth).status_code == 429


def test_old_feedback_purged():
    store = SqliteBetaStore(":memory:")

    async def run():
        await store.add_feedback("idea", "오래된 의견")
        store._conn.execute(
            "UPDATE feedback SET created_at = ?",
            ((datetime.now(timezone.utc) - timedelta(days=100)).isoformat(),),
        )
        await store.add_feedback("idea", "새 의견")
        removed = await store.purge_feedback(90)
        items, total = await store.list_feedback()
        return removed, total, items[0]["message"], await store.purge_feedback(0)

    try:
        assert asyncio.run(run()) == (1, 1, "새 의견", 0)
    finally:
        store.close()


# 익명 사용 통계 -----------------------------------------------------------------


def test_metrics_count_activity(client, new_user, admin):
    writer, reader = new_user(), new_user()
    star = client.post("/api/v1/posts/", json={"content": "통계 시험"}, headers=writer).json()
    client.get(f"/api/v1/posts/{star['id']}", headers=reader)
    client.post(f"/api/v1/posts/{star['id']}/recommend", headers=reader)
    client.post(f"/api/v1/posts/{star['id']}/report", headers=reader)
    client.post("/api/v1/feedback", json={"message": "좋아요"}, headers=reader)

    summary = client.get("/api/v1/admin/metrics?days=3", headers=admin).json()
    assert len(summary["days"]) == 3
    today = summary["days"][0]
    assert today["date"] == metrics.today()
    assert today["new_devices"] == 2
    assert today["stars"] == 1
    assert today["views"] == 1
    assert today["recommends"] == 1
    assert today["reports"] == 1
    assert today["feedback"] == 1
    assert today["active"] == 2
    assert summary["weekly_active"] == 2
    assert summary["totals"]["stars"] == 1


def test_metrics_keep_no_anon_ids(client, auth, sync_redis):
    client.post("/api/v1/posts/", json={"content": "흔적 확인"}, headers=auth)
    anon_id = auth["Authorization"].split(".")[1]
    for key in sync_redis.scan_iter("metrics:*"):
        if sync_redis.type(key) == "hash":
            assert anon_id not in str(sync_redis.hgetall(key))
        assert anon_id not in key


def test_metrics_days_are_korean_time():
    late_utc = datetime(2026, 12, 23, 16, 30, tzinfo=timezone.utc)  # 한국 12월 24일 01:30
    assert metrics.today(late_utc) == "2026-12-24"


def test_invite_use_counted(client, admin, invite_required):
    _make_invite(client, admin, code="COUNTME")
    client.post("/api/v1/auth/anonymous", json={"invite_code": "COUNTME"})
    today = client.get("/api/v1/admin/metrics?days=1", headers=admin).json()["days"][0]
    assert today["invites_used"] == 1
    assert today["new_devices"] == 1


def test_server_errors_counted(client, admin, monkeypatch):
    from app.api.endpoints import posts as posts_endpoint

    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(posts_endpoint.RedisService, "get_active_posts", broken)
    assert client.get("/api/v1/posts/").status_code == 500

    summary = client.get("/api/v1/admin/metrics?days=1", headers=admin).json()
    assert summary["days"][0]["errors"] == 1
    error = summary["recent_errors"][0]
    assert error["path"] == "/api/v1/posts/"
    assert error["method"] == "GET"
    assert error["kind"] == "HTTP 500"


def test_unhandled_errors_counted_once(fake_server, blocklist_store, beta_store):
    """처리되지 않은 예외는 전역 처리기가 한 번만 셉니다."""
    import fakeredis
    from fastapi.testclient import TestClient

    from app.api.deps import get_beta_store, get_blocklist_store, get_star_store
    from app.core.config import get_redis
    from app.main import app

    async def _redis():
        return fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)

    def boom():
        raise RuntimeError("store down")

    app.dependency_overrides[get_redis] = _redis
    app.dependency_overrides[get_star_store] = boom
    app.dependency_overrides[get_blocklist_store] = lambda: blocklist_store
    app.dependency_overrides[get_beta_store] = lambda: beta_store
    try:
        client = TestClient(app, raise_server_exceptions=False)
        assert client.get("/api/v1/posts/permanent").status_code == 500
        sync = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
        assert sync.hget(f"metrics:day:{metrics.today()}", "errors") == "1"
        assert "RuntimeError" in sync.lindex(metrics.ERRORS_KEY, 0)
    finally:
        app.dependency_overrides.clear()


# 상태 확인 ---------------------------------------------------------------------


def test_deep_health_ok(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"redis": "ok", "database": "ok"}}


def test_deep_health_reports_redis_failure(client):
    from app.core.config import get_redis
    from app.main import app

    class DeadRedis:
        async def ping(self):
            raise ConnectionError("down")

    async def _dead():
        return DeadRedis()

    app.dependency_overrides[get_redis] = _dead
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["checks"] == {"redis": "fail", "database": "ok"}
    assert "down" not in response.text


# 운영 설정 ---------------------------------------------------------------------


def test_deploy_files_for_beta():
    import os
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    compose = (root / "docker-compose.prod.yml").read_text()
    assert "BETA_STORE_SQLITE_PATH: /app/data/beta.db" in compose
    assert "SALSTAR_ROBOTS_TAG" in compose
    assert 'X-Robots-Tag "{$SALSTAR_ROBOTS_TAG}"' in (root / "deploy" / "Caddyfile").read_text()
    for script in ("backup.sh", "restore.sh", "watchdog.sh", "install-ops.sh"):
        path = root / "deploy" / script
        assert os.access(path, os.X_OK), script
    assert "deploy/ops.env" in (root / ".gitignore").read_text().splitlines()
