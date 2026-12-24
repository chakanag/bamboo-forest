"""
보안·개인정보 점검에서 고친 것들

- 같은 네트워크(IP)에서 한 별에 반영하는 조회·공감·신고 수 상한 (토큰 여러 개로 조작 방지)
- IP당 하루 익명 토큰 발급 상한
- 관리자 별 확인·삭제 (살아 있는 별, 영원히 남는 별)
- API 보안 헤더와 CORS
- 운영 로그 순환 설정
"""

from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import events
from app.services.ip_quota import has_room
from app.api.endpoints.posts import NETWORK_RECOMMEND_MESSAGE, NETWORK_REPORT_MESSAGE

ROOT = Path(__file__).resolve().parent.parent
settings = get_settings()


def _create(client, auth, content="별 하나"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _from(ip: str, headers: dict) -> dict:
    return {**headers, "X-Forwarded-For": ip}


@pytest.fixture
def ip_limits(monkeypatch):
    """네트워크당 상한을 켜고, X-Forwarded-For로 IP를 바꿔 가며 시험합니다."""
    monkeypatch.setattr(settings, "trust_forwarded_for", True)
    monkeypatch.setattr(settings, "reaction_ip_limit_view", 2)
    monkeypatch.setattr(settings, "reaction_ip_limit_recommend", 2)
    monkeypatch.setattr(settings, "reaction_ip_limit_report", 2)


class TestNetworkReactionLimit:
    def test_recommend_capped_per_network(self, client, auth, new_user, ip_limits):
        post_id = _create(client, auth)
        url = f"/api/v1/posts/{post_id}/recommend"
        for _ in range(2):
            r = client.post(url, headers=_from("1.1.1.1", new_user()))
            assert r.json()["success"] is True
        blocked = client.post(url, headers=_from("1.1.1.1", new_user()))
        assert blocked.status_code == 200
        body = blocked.json()
        assert body["success"] is False
        assert body["message"] == NETWORK_RECOMMEND_MESSAGE
        assert body["recommendations"] == 2
        # 다른 네트워크는 그대로 반영됩니다.
        other = client.post(url, headers=_from("2.2.2.2", new_user()))
        assert other.json()["success"] is True
        assert other.json()["recommendations"] == 3

    def test_one_network_cannot_make_star_permanent(self, client, auth, new_user, ip_limits):
        post_id = _create(client, auth)
        url = f"/api/v1/posts/{post_id}/recommend"
        for _ in range(30):
            client.post(url, headers=_from("1.1.1.1", new_user()))
        star = client.get(f"/api/v1/posts/{post_id}").json()
        assert star["status"] == "active"
        assert star["recommendations"] == 2

    def test_duplicate_press_does_not_use_quota(self, client, auth, new_user, ip_limits):
        post_id = _create(client, auth)
        url = f"/api/v1/posts/{post_id}/recommend"
        me = _from("1.1.1.1", new_user())
        for _ in range(3):
            client.post(url, headers=me)
        second = client.post(url, headers=_from("1.1.1.1", new_user()))
        assert second.json()["success"] is True

    def test_report_capped_per_network(self, client, auth, new_user, ip_limits):
        post_id = _create(client, auth)
        url = f"/api/v1/posts/{post_id}/report"
        for _ in range(2):
            assert client.post(url, headers=_from("1.1.1.1", new_user())).json()["success"]
        blocked = client.post(url, headers=_from("1.1.1.1", new_user())).json()
        assert blocked["success"] is False
        assert blocked["message"] == NETWORK_REPORT_MESSAGE
        assert blocked["reports"] == 2

    def test_view_counted_up_to_cap_but_still_shown(self, client, auth, new_user, ip_limits):
        post_id = _create(client, auth, "보이기는 해요")
        for _ in range(4):
            r = client.get(f"/api/v1/posts/{post_id}", headers=_from("1.1.1.1", new_user()))
            assert r.status_code == 200
            assert r.json()["content"] == "보이기는 해요"
        assert client.get(f"/api/v1/posts/{post_id}").json()["views"] == 2

    def test_permanent_star_reactions_capped(
        self, client, auth, new_user, ip_limits, monkeypatch, star_store
    ):
        # 상한을 끈 채 영원히 남는 별을 만든 뒤 다시 켭니다.
        monkeypatch.setattr(settings, "reaction_ip_limit_recommend", 0)
        post_id = _create(client, auth)
        url = f"/api/v1/posts/{post_id}/recommend"
        needed = settings.star_permanent_score // settings.star_recommend_points
        for i in range(needed):
            client.post(url, headers=_from(f"10.0.0.{i}", new_user()))
        assert client.get(f"/api/v1/posts/{post_id}").json()["status"] == "permanent"
        monkeypatch.setattr(settings, "reaction_ip_limit_recommend", 2)
        results = [
            client.post(url, headers=_from("3.3.3.3", new_user())).json() for _ in range(3)
        ]
        assert [r["success"] for r in results] == [True, True, False]
        assert results[-1]["message"] == NETWORK_RECOMMEND_MESSAGE

        report_url = f"/api/v1/posts/{post_id}/report"
        reports = [
            client.post(report_url, headers=_from("3.3.3.3", new_user())).json()
            for _ in range(3)
        ]
        assert [r["success"] for r in reports] == [True, True, False]

    def test_missing_star_still_404(self, client, new_user, ip_limits):
        r = client.post("/api/v1/posts/post_nope/recommend", headers=new_user())
        assert r.status_code == 404

    async def test_zero_limit_turns_check_off(self, redis_client, monkeypatch):
        monkeypatch.setattr(settings, "reaction_ip_limit_recommend", 0)
        assert await has_room(redis_client, "recommend", "post_x", "ip")

    def test_quota_keys_expire(self, client, auth, new_user, ip_limits, sync_redis):
        post_id = _create(client, auth)
        client.post(f"/api/v1/posts/{post_id}/recommend", headers=_from("1.1.1.1", new_user()))
        keys = sync_redis.keys(f"iq:recommend:{post_id}:*")
        assert len(keys) == 1
        # 원래 IP는 키에 들어가지 않습니다.
        assert "1.1.1.1" not in str(keys[0])
        ttl = sync_redis.ttl(keys[0])
        assert 0 < ttl <= settings.reaction_ip_window


class TestTokenDailyLimit:
    def test_daily_cap(self, client, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_token_per_day", 2)
        assert client.post("/api/v1/auth/anonymous").status_code == 201
        assert client.post("/api/v1/auth/anonymous").status_code == 201
        blocked = client.post("/api/v1/auth/anonymous")
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 3600


class TestAdminStarRemoval:
    def test_requires_admin(self, client, auth):
        post_id = _create(client, auth)
        assert client.get(f"/api/v1/admin/stars/{post_id}").status_code == 401
        assert client.delete(f"/api/v1/admin/stars/{post_id}").status_code == 401
        assert client.delete(f"/api/v1/admin/stars/{post_id}", headers=auth).status_code == 401

    def test_rejects_odd_ids(self, client, admin):
        assert client.get("/api/v1/admin/stars/post*", headers=admin).status_code == 422

    def test_admin_sees_blinded_content(self, client, auth, admin, sync_redis):
        post_id = _create(client, auth, "가려진 글")
        sync_redis.hset(f"post:{post_id}", "status", "blinded")
        assert client.get(f"/api/v1/posts/{post_id}").json()["content"] == ""
        seen = client.get(f"/api/v1/admin/stars/{post_id}", headers=admin)
        assert seen.status_code == 200
        body = seen.json()
        assert body["content"] == "가려진 글"
        assert body["status"] == "blinded"
        assert body["location"] == "live"

    def test_admin_view_does_not_count(self, client, auth, admin):
        post_id = _create(client, auth)
        client.get(f"/api/v1/admin/stars/{post_id}", headers=admin)
        assert client.get(f"/api/v1/posts/{post_id}").json()["views"] == 0

    def test_delete_live_star(self, client, auth, new_user, admin, sync_redis, monkeypatch):
        published = []

        async def _publish(_redis, event_type, data):
            published.append((event_type, data))

        monkeypatch.setattr(events, "publish", _publish)
        post_id = _create(client, auth, "지워질 별")
        client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())

        r = client.delete(f"/api/v1/admin/stars/{post_id}", headers=admin)
        assert r.status_code == 204
        assert client.get(f"/api/v1/posts/{post_id}").status_code == 404
        assert post_id not in [p["id"] for p in client.get("/api/v1/posts/").json()["posts"]]
        assert not sync_redis.exists(f"post:{post_id}", f"post:{post_id}:acts")
        for key in ("posts:active", "posts:expiring", "posts:rank:views", "posts:rank:recs"):
            assert sync_redis.zscore(key, post_id) is None
        assert (events.STAR_FADED, {"id": post_id}) in published
        # 두 번째는 없음
        assert client.delete(f"/api/v1/admin/stars/{post_id}", headers=admin).status_code == 404

    def test_delete_permanent_star(self, client, auth, new_user, admin, star_store):
        post_id = _create(client, auth, "영원할 뻔한 별")
        needed = settings.star_permanent_score // settings.star_recommend_points
        for _ in range(needed):
            client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())
        listed = client.get("/api/v1/posts/permanent").json()["posts"]
        assert post_id in [p["id"] for p in listed]

        seen = client.get(f"/api/v1/admin/stars/{post_id}", headers=admin).json()
        assert seen["location"] == "permanent"
        assert seen["content"] == "영원할 뻔한 별"

        assert client.delete(f"/api/v1/admin/stars/{post_id}", headers=admin).status_code == 204
        assert client.get(f"/api/v1/posts/{post_id}").status_code == 404
        listed = client.get("/api/v1/posts/permanent").json()["posts"]
        assert post_id not in [p["id"] for p in listed]
        count = star_store._conn.execute(
            "SELECT COUNT(*) FROM star_reactions WHERE star_id = ?", (post_id,)
        ).fetchone()[0]
        assert count == 0

    def test_delete_missing(self, client, admin):
        assert client.delete("/api/v1/admin/stars/post_nope", headers=admin).status_code == 404
        assert client.get("/api/v1/admin/stars/post_nope", headers=admin).status_code == 404


class TestSecurityHeaders:
    def test_basic_headers_everywhere(self, client):
        r = client.get("/health")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "no-referrer"

    def test_token_responses_not_cached(self, client, admin):
        r = client.post("/api/v1/auth/anonymous")
        assert r.headers["cache-control"] == "no-store"
        r = client.get("/api/v1/admin/session", headers=admin)
        assert r.headers["cache-control"] == "no-store"

    def test_public_reads_keep_default_caching(self, client):
        assert "cache-control" not in client.get("/api/v1/posts/").headers

    def test_cors_without_credentials(self, client):
        r = client.options(
            "/api/v1/posts/",
            headers={
                "Origin": "https://salstar.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert r.status_code == 200
        assert "access-control-allow-credentials" not in r.headers


class TestDeployHardening:
    def test_every_service_rotates_logs(self):
        compose = (ROOT / "docker-compose.prod.yml").read_text()
        assert 'max-size: "10m"' in compose
        services = compose.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
        names = [
            line.strip().rstrip(":")
            for line in services.splitlines()
            if line.startswith("  ") and not line.startswith("   ") and line.strip().endswith(":")
        ]
        assert names == ["caddy", "web", "api", "redis"]
        assert services.count("logging: *default-logging") == len(names)

    def test_caddy_blocks_framing(self):
        caddyfile = (ROOT / "deploy" / "Caddyfile").read_text()
        assert "frame-ancestors 'none'" in caddyfile
        assert 'X-Frame-Options "DENY"' in caddyfile
        assert "Permissions-Policy" in caddyfile


class TestAdminStarList:
    """ID를 몰라도 관리자가 별을 찾아 지울 수 있게 하는 목록"""

    def test_requires_admin(self, client, auth):
        assert client.get("/api/v1/admin/stars").status_code == 401
        assert client.get("/api/v1/admin/stars", headers=auth).status_code == 401

    def test_live_list_newest_first_with_blinded_content(self, client, auth, admin, sync_redis):
        first = _create(client, auth, "첫 번째 별")
        second = _create(client, auth, "두 번째 별")
        sync_redis.hset(f"post:{first}", "status", "blinded")
        body = client.get("/api/v1/admin/stars", headers=admin).json()
        assert body["total"] == 2
        assert [s["id"] for s in body["stars"]] == [second, first]
        blinded = body["stars"][1]
        assert blinded["content"] == "첫 번째 별"
        assert blinded["status"] == "blinded"
        assert blinded["location"] == "live"

    def test_live_search_and_reported_filter(self, client, auth, new_user, admin):
        target = _create(client, auth, "전화번호를 알려줄게")
        _create(client, auth, "평범한 하루")
        found = client.get("/api/v1/admin/stars", params={"q": "알려줄"}, headers=admin).json()
        assert [s["id"] for s in found["stars"]] == [target]

        assert client.get(
            "/api/v1/admin/stars", params={"reported": True}, headers=admin
        ).json()["total"] == 0
        client.post(f"/api/v1/posts/{target}/report", headers=new_user())
        reported = client.get("/api/v1/admin/stars", params={"reported": True}, headers=admin)
        assert [s["id"] for s in reported.json()["stars"]] == [target]

    def test_live_paging(self, client, auth, admin):
        ids = [_create(client, auth, f"별 {i}") for i in range(5)]
        page2 = client.get(
            "/api/v1/admin/stars", params={"page": 2, "per_page": 2}, headers=admin
        ).json()
        assert page2["total"] == 5
        assert [s["id"] for s in page2["stars"]] == [ids[2], ids[1]]

    def test_admin_list_does_not_count_views(self, client, auth, admin):
        post_id = _create(client, auth)
        client.get("/api/v1/admin/stars", headers=admin)
        assert client.get(f"/api/v1/posts/{post_id}").json()["views"] == 0

    def test_permanent_list_search_and_delete(self, client, auth, new_user, admin):
        post_id = _create(client, auth, "영원히 남을 비밀 이야기")
        needed = settings.star_permanent_score // settings.star_recommend_points
        for _ in range(needed):
            client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())
        listed = client.get(
            "/api/v1/admin/stars", params={"where": "permanent", "q": "비밀"}, headers=admin
        ).json()
        assert listed["total"] == 1
        assert listed["stars"][0]["id"] == post_id
        assert listed["stars"][0]["location"] == "permanent"
        assert client.get(
            "/api/v1/admin/stars", params={"where": "permanent", "q": "없는 말"}, headers=admin
        ).json()["total"] == 0

        assert client.delete(f"/api/v1/admin/stars/{post_id}", headers=admin).status_code == 204
        assert client.get(
            "/api/v1/admin/stars", params={"where": "permanent"}, headers=admin
        ).json()["total"] == 0

    def test_like_wildcards_are_literal(self, client, auth, new_user, admin):
        post_id = _create(client, auth, "할인 50% 이벤트")
        needed = settings.star_permanent_score // settings.star_recommend_points
        for _ in range(needed):
            client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())
        hit = client.get(
            "/api/v1/admin/stars", params={"where": "permanent", "q": "50%"}, headers=admin
        ).json()
        assert hit["total"] == 1
        miss = client.get(
            "/api/v1/admin/stars", params={"where": "permanent", "q": "%%없음"}, headers=admin
        ).json()
        assert miss["total"] == 0

    def test_rejects_unknown_where(self, client, admin):
        r = client.get("/api/v1/admin/stars", params={"where": "all"}, headers=admin)
        assert r.status_code == 422
