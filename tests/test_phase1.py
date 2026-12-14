"""
1단계 코어 API 테스트

- 익명 토큰: 발급, 위조·변조 거절, IP당 발급 제한
- 1인 1회: 조회·공감·신고는 익명 ID당 한 번만 반영
- 별 수명 규칙: 밝기 점수만큼 수명 연장, 상한, 밝기 0~1
- 영원히 남는 별: 기준 점수에 닿으면 영구 저장소로 옮겨지고 계속 반응을 받음
- 속도 제한: 작성·공감·신고
"""

import pytest

from app.core.anon import issue_token, verify_token
from app.core.config import Settings, get_settings
from app.services.lifecycle import migrate_promoted
from app.services.redis_service import PROMOTE_KEY, RedisService
from app.services.star_store import SqliteStarStore

settings = get_settings()
PERMANENT_RECS = settings.star_permanent_score // settings.star_recommend_points  # 20명


def _create(client, auth, content="별 하나"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_permanent(client, post_id, new_user):
    last = None
    for _ in range(PERMANENT_RECS):
        last = client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())
    return last.json()


class TestAnonToken:
    def test_issue_and_verify(self):
        anon_id, token = issue_token()
        assert verify_token(token) == anon_id

    @pytest.mark.parametrize(
        "token",
        [
            "",
            "garbage",
            "v1.anon_abc.wrongsignature",
            "v2.anon_abc.sig",
        ],
    )
    def test_rejects_forged_tokens(self, token):
        assert verify_token(token) is None

    def test_rejects_tampered_anon_id(self):
        _, token = issue_token()
        version, _, signature = token.split(".")
        assert verify_token(f"{version}.anon_someoneelse.{signature}") is None

    def test_bad_token_is_401(self, client, auth):
        post_id = _create(client, auth)
        response = client.post(
            f"/api/v1/posts/{post_id}/recommend",
            headers={"Authorization": "Bearer v1.anon_fake.bad"},
        )
        assert response.status_code == 401

    def test_token_issuance_is_rate_limited_per_ip(self, client, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_token_per_hour", 2)
        assert client.post("/api/v1/auth/anonymous").status_code == 201
        assert client.post("/api/v1/auth/anonymous").status_code == 201

        response = client.post("/api/v1/auth/anonymous")

        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) > 0

    def test_openapi_declares_bearer_auth(self, client):
        schema = client.get("/openapi.json").json()
        assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"


class TestOnePerUser:
    def test_recommend_counts_once_per_user(self, client, auth):
        post_id = _create(client, auth)

        first = client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth).json()
        second = client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth).json()

        assert first["success"] is True
        assert second["success"] is False
        assert second["already_recommended"] is True
        assert second["recommendations"] == 1
        assert second["score"] == first["score"] == 5

    def test_report_counts_once_per_user(self, client, auth):
        post_id = _create(client, auth)

        for _ in range(60):  # 한 사람이 아무리 눌러도 블라인드되지 않음
            data = client.post(f"/api/v1/posts/{post_id}/report", headers=auth).json()

        assert data["reports"] == 1
        assert data["already_reported"] is True
        detail = client.get(f"/api/v1/posts/{post_id}").json()
        assert detail["status"] == "active"

    def test_view_counts_once_per_user(self, client, auth):
        post_id = _create(client, auth)

        for _ in range(5):
            data = client.get(f"/api/v1/posts/{post_id}", headers=auth).json()

        assert data["views"] == 1
        assert data["score"] == 1


class TestLifetimeRules:
    async def test_view_and_recommend_extend_life_by_points(self, redis_client):
        service = RedisService(redis_client)
        post = await service.create_post("내용", tags=[])

        view = await service.view_post(post["id"], "anon_a")
        rec = await service.recommend_post(post["id"], "anon_b")

        assert view.score == 1
        assert view.ttl >= 600 + 60 - 2
        assert rec.score == 6
        assert rec.ttl >= 600 + 6 * 60 - 2

    async def test_life_is_capped(self, redis_client, monkeypatch):
        monkeypatch.setattr(settings, "star_max_ttl", 700)
        service = RedisService(redis_client)
        post = await service.create_post("내용", tags=[])

        rec = await service.recommend_post(post["id"], "anon_a")

        assert rec.ttl == 700
        assert await redis_client.ttl(f"post:{post['id']}") == 700

    async def test_reaction_record_expires_with_star(self, redis_client):
        service = RedisService(redis_client)
        post = await service.create_post("내용", tags=[])

        await service.recommend_post(post["id"], "anon_a")

        post_ttl = await redis_client.ttl(f"post:{post['id']}")
        acts_ttl = await redis_client.ttl(f"post:{post['id']}:acts")
        assert abs(post_ttl - acts_ttl) <= 1

    def test_brightness_and_expires_at_in_response(self, client, auth, new_user):
        post_id = _create(client, auth)
        for _ in range(4):
            client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())

        data = client.get(f"/api/v1/posts/{post_id}").json()

        assert data["score"] == 20
        assert data["brightness"] == 0.2
        assert data["expires_at"] is not None


class TestPermanentStars:
    def test_star_becomes_permanent_and_moves_to_store(
        self, client, auth, new_user, sync_redis, star_store
    ):
        post_id = _create(client, auth, "영원히 남을 별")

        last = _make_permanent(client, post_id, new_user)

        assert last["promoted"] is True
        assert last["is_permanent"] is True
        assert last["brightness"] == 1.0
        assert last["ttl_seconds"] == 0
        assert "영원히" in last["message"]
        # Redis에서는 빠지고
        assert sync_redis.exists(f"post:{post_id}") == 0
        assert sync_redis.exists(f"post:{post_id}:acts") == 0
        assert sync_redis.zscore(PROMOTE_KEY, post_id) is None
        assert post_id not in [p["id"] for p in client.get("/api/v1/posts/").json()["posts"]]
        # 영구 저장소와 별자리 목록에는 있음
        detail = client.get(f"/api/v1/posts/{post_id}").json()
        assert detail["status"] == "permanent"
        assert detail["content"] == "영원히 남을 별"
        assert detail["ttl_seconds"] == 0
        assert detail["expires_at"] is None
        assert detail["recommendations"] == PERMANENT_RECS
        listed = client.get("/api/v1/posts/permanent").json()
        assert listed["total"] == 1
        assert listed["posts"][0]["id"] == post_id

    def test_permanent_star_keeps_one_per_user(self, client, auth, new_user):
        post_id = _create(client, auth)
        voters = [new_user() for _ in range(PERMANENT_RECS)]
        for headers in voters:
            client.post(f"/api/v1/posts/{post_id}/recommend", headers=headers)

        again = client.post(f"/api/v1/posts/{post_id}/recommend", headers=voters[0]).json()
        newcomer = client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user()).json()

        assert again["already_recommended"] is True
        assert again["recommendations"] == PERMANENT_RECS
        assert newcomer["success"] is True
        assert newcomer["is_permanent"] is True
        assert newcomer["recommendations"] == PERMANENT_RECS + 1

    def test_permanent_star_view_counts_once(self, client, auth, new_user):
        post_id = _create(client, auth)
        _make_permanent(client, post_id, new_user)
        viewer = new_user()

        client.get(f"/api/v1/posts/{post_id}", headers=viewer)
        data = client.get(f"/api/v1/posts/{post_id}", headers=viewer).json()

        assert data["views"] == 1

    def test_permanent_star_can_be_reported_and_blinded(
        self, client, auth, new_user, monkeypatch
    ):
        monkeypatch.setattr(settings, "report_blind_threshold", 3)
        post_id = _create(client, auth, "나중에 문제가 된 별")
        _make_permanent(client, post_id, new_user)
        reporter = new_user()

        client.post(f"/api/v1/posts/{post_id}/report", headers=reporter)
        dup = client.post(f"/api/v1/posts/{post_id}/report", headers=reporter).json()
        client.post(f"/api/v1/posts/{post_id}/report", headers=new_user())
        last = client.post(f"/api/v1/posts/{post_id}/report", headers=new_user()).json()

        assert dup["already_reported"] is True
        assert last["reports"] == 3
        assert "블라인드" in last["message"]
        detail = client.get(f"/api/v1/posts/{post_id}").json()
        assert detail["status"] == "blinded"
        assert detail["content"] == ""
        assert client.get("/api/v1/posts/permanent").json()["total"] == 0
        rec = client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user()).json()
        assert rec["success"] is False

    def test_blinded_star_is_never_promoted(self, client, auth, new_user, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 1)
        post_id = _create(client, auth)
        client.post(f"/api/v1/posts/{post_id}/report", headers=new_user())

        last = _make_permanent(client, post_id, new_user)

        assert last["success"] is False
        assert client.get("/api/v1/posts/permanent").json()["total"] == 0

    async def test_store_failure_keeps_star_and_retries(self, redis_client, monkeypatch):
        service = RedisService(redis_client)
        store = SqliteStarStore(":memory:")
        post = await service.create_post("내용", tags=[], author_id="anon_writer")
        for i in range(PERMANENT_RECS):
            result = await service.recommend_post(post["id"], f"anon_{i}")
        assert result.promoted

        async def broken_save(*args, **kwargs):
            raise RuntimeError("저장소 장애")

        monkeypatch.setattr(store, "save_star", broken_save)
        assert await migrate_promoted(service, store) == 0
        # 저장에 실패해도 별은 TTL 없이 남아 있고 대기열에도 있음
        assert await redis_client.ttl(f"post:{post['id']}") == -1
        assert await redis_client.zscore(PROMOTE_KEY, post["id"]) is not None
        await service.cleanup_expired_indexes()
        assert await redis_client.exists(f"post:{post['id']}") == 1

        monkeypatch.undo()
        assert await migrate_promoted(service, store) == 1
        star = await store.get_star(post["id"])
        assert star["status"] == "permanent"
        assert star["author_id"] == "anon_writer"
        assert star["recommendations"] == PERMANENT_RECS
        assert await redis_client.exists(f"post:{post['id']}") == 0
        dup = await store.react(post["id"], "anon_0", "recommend", 50)
        assert dup.duplicate is True
        store.close()

    async def test_sqlite_store_persists_to_file(self, tmp_path):
        path = str(tmp_path / "stars.db")
        store = SqliteStarStore(path)
        star = {
            "id": "post_abc",
            "content_type": "text",
            "content": "남는 별",
            "tags": ["일상"],
            "author_id": None,
            "created_at": "2026-12-14T00:00:00+00:00",
            "promoted_at": "2026-12-14T00:10:00+00:00",
            "views": 3,
            "recommendations": 20,
            "reports": 0,
            "score": 103,
            "status": "permanent",
        }
        await store.save_star(star, [("anon_a", "recommend")])
        await store.save_star(star, [("anon_a", "recommend")])  # 다시 저장해도 안전
        store.close()

        reopened = SqliteStarStore(path)
        loaded = await reopened.get_star("post_abc")
        stars, total = await reopened.list_stars(1, 20)
        reopened.close()

        assert loaded["tags"] == ["일상"]
        assert loaded["recommendations"] == 20
        assert total == 1 and stars[0]["id"] == "post_abc"


class TestRateLimits:
    def test_post_rate_limit_per_user(self, client, auth, new_user, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_post_per_minute", 2)
        _create(client, auth)
        _create(client, auth)

        blocked = client.post("/api/v1/posts/", json={"content": "세 번째"}, headers=auth)

        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        _create(client, new_user())  # 다른 사람은 쓸 수 있음

    def test_post_rate_limit_per_ip(self, client, new_user, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_post_ip_per_minute", 2)
        _create(client, new_user())
        _create(client, new_user())

        blocked = client.post("/api/v1/posts/", json={"content": "x"}, headers=new_user())

        assert blocked.status_code == 429

    def test_reaction_rate_limit(self, client, auth, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_reaction_per_minute", 3)
        ids = [_create(client, auth) for _ in range(4)]

        codes = [
            client.post(f"/api/v1/posts/{i}/recommend", headers=auth).status_code for i in ids
        ]

        assert codes == [200, 200, 200, 429]

    def test_zero_disables_limit(self, client, auth, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_post_per_minute", 0)
        for _ in range(5):
            _create(client, auth)


def test_old_env_keys_are_ignored(tmp_path):
    env = tmp_path / ".env"
    env.write_text("RECOMMENDATION_EXTENSION_TTL=300\nHALL_OF_FAME_VIEW_THRESHOLD=100000\n")
    loaded = Settings(_env_file=str(env))
    assert loaded.star_permanent_score == settings.star_permanent_score
