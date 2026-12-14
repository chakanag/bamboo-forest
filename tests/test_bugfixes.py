"""
0단계 버그 수정 회귀 테스트

각 테스트 이름 위 주석에 어떤 버그를 막는지 적어 두었습니다.
"""

import json

import pytest

from app.services.ai_service import AIService, parse_tags
from app.services.redis_service import RedisService


def _create(client, auth, content="테스트 게시글"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201
    return response.json()["id"]


class TestViewCounting:
    """버그: 목록·랭킹·추천·신고만 해도 조회수가 오르던 문제"""

    def test_list_does_not_increase_views(self, client, auth):
        post_id = _create(client, auth)

        for _ in range(3):
            assert client.get("/api/v1/posts/").status_code == 200

        posts = client.get("/api/v1/posts/").json()["posts"]
        assert posts[0]["id"] == post_id
        assert posts[0]["views"] == 0

    def test_ranking_does_not_increase_views(self, client, auth):
        post_id = _create(client, auth)

        client.get("/api/v1/posts/ranking/views")
        client.get("/api/v1/posts/ranking/recs")

        assert client.get("/api/v1/posts/").json()["posts"][0]["views"] == 0
        assert client.get(f"/api/v1/posts/{post_id}", headers=auth).json()["views"] == 1

    def test_recommend_and_report_do_not_increase_views(self, client, auth):
        post_id = _create(client, auth)

        client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth)
        client.post(f"/api/v1/posts/{post_id}/report", headers=auth)

        assert client.get("/api/v1/posts/").json()["posts"][0]["views"] == 0

    def test_detail_view_returns_fresh_count_and_updates_ranking(self, client, auth, new_user):
        post_id = _create(client, auth)

        for expected in (1, 2, 3):
            data = client.get(f"/api/v1/posts/{post_id}", headers=new_user()).json()
            assert data["views"] == expected  # 증가된 값이 바로 응답에 반영

        ranking = client.get("/api/v1/posts/ranking/views").json()
        assert ranking[0]["id"] == post_id
        assert ranking[0]["views"] == 3


class TestBlindedPost:
    """버그: 블라인드된 게시글을 추천하면 500 에러"""

    def test_recommend_blinded_post_returns_failure_not_500(self, client, auth, new_user):
        post_id = _create(client, auth)
        for _ in range(50):
            client.post(f"/api/v1/posts/{post_id}/report", headers=new_user())

        response = client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert data["recommendations"] == 0
        assert data["ttl_seconds"] > 0

    def test_blind_message_only_once(self, client, auth, new_user):
        post_id = _create(client, auth)
        messages = [
            client.post(f"/api/v1/posts/{post_id}/report", headers=new_user()).json()[
                "message"
            ]
            for _ in range(52)
        ]
        assert sum("블라인드" in m for m in messages) == 1
        assert "블라인드" in messages[49]

    def test_blinded_post_hidden_from_list_and_ranking(self, client, auth, new_user):
        blinded = _create(client, auth, "신고될 글")
        normal = _create(client, auth, "멀쩡한 글")
        for _ in range(50):
            client.post(f"/api/v1/posts/{blinded}/report", headers=new_user())
        for _ in range(3):
            client.post(f"/api/v1/posts/{blinded}/recommend", headers=new_user())  # 실패해야 함

        listed = [p["id"] for p in client.get("/api/v1/posts/").json()["posts"]]
        ranked = [p["id"] for p in client.get("/api/v1/posts/ranking/recs").json()]
        assert listed == [normal]
        assert ranked == [normal]


class TestAITags:
    """버그: AI 태그가 'tags_json' 필드에 파이썬 문자열로 저장돼 화면에 안 나오던 문제"""

    def test_tags_visible_after_background_tagging(self, client, auth, fake_openai):
        post_id = _create(client, auth)  # TestClient는 응답 후 백그라운드 작업을 바로 실행

        assert len(fake_openai.calls) == 1
        assert client.get(f"/api/v1/posts/{post_id}").json()["tags"] == ["일상", "감성"]
        assert client.get("/api/v1/posts/").json()["posts"][0]["tags"] == [
            "일상",
            "감성",
        ]

    async def test_tags_stored_as_json_in_tags_field(self, redis_client):
        post = await RedisService(redis_client).create_post("내용", tags=[])
        await AIService(redis_client).tag_post(post["id"], "내용")

        raw = await redis_client.hgetall(f"post:{post['id']}")
        assert "tags_json" not in raw
        assert json.loads(raw["tags"]) == ["일상", "감성"]

    async def test_tagging_expired_post_does_not_create_ghost_key(self, redis_client):
        post = await RedisService(redis_client).create_post("내용", tags=[])
        await redis_client.delete(f"post:{post['id']}")  # 태깅 전에 만료됐다고 가정

        await AIService(redis_client).tag_post(post["id"], "내용")

        assert await redis_client.exists(f"post:{post['id']}") == 0

    @pytest.mark.parametrize(
        "reply, expected",
        [
            ('["일상", "감성"]', ["일상", "감성"]),
            ("['질문', '개발']", ["질문", "개발"]),
            (
                '```json\n["#고민", "고민", "아주아주긴태그"]\n```',
                ["고민", "아주아주긴"],
            ),
            ("태그: 일상", ["기타"]),
            ("", ["기타"]),
        ],
    )
    def test_parse_tags(self, reply, expected):
        assert parse_tags(reply) == expected


class TestGhostKeys:
    """버그: 만료된 글에 추천·신고·조회가 들어가면 TTL 없는 유령 키가 생기던 문제"""

    @pytest.mark.parametrize("action", ["recommend_post", "report_post", "view_post"])
    async def test_actions_on_expired_post_create_nothing(self, redis_client, action):
        service = RedisService(redis_client)
        post = await service.create_post("내용", tags=[])
        await redis_client.delete(f"post:{post['id']}")

        result = await getattr(service, action)(post["id"], "anon_test")

        assert result.code == 0  # 별 없음
        assert await redis_client.exists(f"post:{post['id']}") == 0

    def test_expired_post_returns_404(self, client, auth, sync_redis):
        post_id = _create(client, auth)
        sync_redis.delete(f"post:{post_id}")  # 만료 상황 흉내

        assert client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth).status_code == 404
        assert client.post(f"/api/v1/posts/{post_id}/report", headers=auth).status_code == 404
        assert client.get(f"/api/v1/posts/{post_id}", headers=auth).status_code == 404
        assert sync_redis.exists(f"post:{post_id}") == 0
        assert sync_redis.exists(f"post:{post_id}:acts") == 0


class TestExtendedPostIndex:
    """버그: 추천으로 연장된 글이 원래 만료 시각에 목록 인덱스에서 빠지던 문제"""

    async def test_extension_moves_expiring_score(self, redis_client):
        service = RedisService(redis_client)
        post = await service.create_post("내용", tags=[])
        before = await redis_client.zscore("posts:expiring", post["id"])

        await service.recommend_post(post["id"], "anon_a")  # 5점 × 60초 = 300초 연장

        after = await redis_client.zscore("posts:expiring", post["id"])
        assert after >= before + 300 - 2

    async def test_cleanup_keeps_live_posts_and_removes_dead_ones(self, redis_client):
        service = RedisService(redis_client)
        alive = await service.create_post("살아 있는 글", tags=[])
        dead = await service.create_post("만료된 글", tags=[])
        await redis_client.delete(f"post:{dead['id']}")

        # 둘 다 만료 시각이 지난 것처럼 인덱스를 조작 (연장 정보가 늦게 반영된 경우)
        await redis_client.zadd("posts:expiring", {alive["id"]: 1, dead["id"]: 1})

        await service.cleanup_expired_indexes()

        active = await redis_client.zrange("posts:active", 0, -1)
        assert alive["id"] in active
        assert dead["id"] not in active
        for key in ("posts:rank:views", "posts:rank:recs", "posts:expiring"):
            assert await redis_client.zscore(key, dead["id"]) is None
        # 살아 있는 글의 만료 시각은 실제 TTL 기준으로 보정됨
        assert await redis_client.zscore("posts:expiring", alive["id"]) > 1
