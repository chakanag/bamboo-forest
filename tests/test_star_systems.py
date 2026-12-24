"""
행성계·은하 테스트

- 이야기(행성): 쓰기·목록, 모더레이션, 부모 별 수명 연장(한 사람당 한 번), 가득 참, 가려진 별
- 수명: 이야기는 부모 별과 함께 사라지고, 별이 영원히 남으면 이야기도 영구 저장소로 옮겨짐
- 이야기 공감·신고: 1인 1회, 가림 기준, 영원히 남는 별의 이야기
- 행성계 잇기: 별지기의 요청과 상대 별지기의 수락, 거절·끊기, 행성계끼리만, 은하 계산,
  사라진·가려진 별의 선 정리, 비슷한 이야기 추천
- 관리자: 이야기 확인·지우기
"""

import pytest

from app.core.config import get_settings
from app.services import star_systems as ss
from app.services.lifecycle import migrate_promoted
from app.services.redis_service import RedisService

settings = get_settings()
PERMANENT_RECS = settings.star_permanent_score // settings.star_recommend_points


def _create(client, auth, content="별 하나"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _reply(client, auth, star_id, content="이어 쓰는 이야기"):
    return client.post(f"/api/v1/posts/{star_id}/replies", json={"content": content}, headers=auth)


def _make_system(client, new_user, star_id, count=None):
    for i in range(count or settings.system_min_planets):
        response = _reply(client, new_user(), star_id, f"이야기 {i}")
        assert response.status_code == 201, response.text


def _make_permanent(client, post_id, new_user):
    last = None
    for _ in range(PERMANENT_RECS):
        last = client.post(f"/api/v1/posts/{post_id}/recommend", headers=new_user())
    return last.json()


class TestReplies:
    def test_create_and_list(self, client, auth):
        star_id = _create(client, auth)

        response = _reply(client, auth, star_id, "  첫 이야기  ")

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["reply"]["content"] == "첫 이야기"
        assert body["reply"]["star_id"] == star_id
        assert body["reply"]["status"] == "active"
        assert body["star"]["planets"] == 1
        assert body["star"]["is_system"] is False
        assert "author_id" not in body["reply"]

        listed = client.get(f"/api/v1/posts/{star_id}/replies").json()
        assert listed["total"] == 1
        assert listed["replies"][0]["content"] == "첫 이야기"
        assert listed["system_min_planets"] == settings.system_min_planets

        star = client.get(f"/api/v1/posts/{star_id}").json()
        assert star["planets"] == 1

    def test_requires_token(self, client, auth):
        star_id = _create(client, auth)
        response = client.post(f"/api/v1/posts/{star_id}/replies", json={"content": "익명"})
        assert response.status_code == 401

    def test_rejects_empty_and_long(self, client, auth):
        star_id = _create(client, auth)
        assert _reply(client, auth, star_id, "   ").status_code == 422
        assert _reply(client, auth, star_id, "가" * 201).status_code == 422

    def test_unknown_star_is_404(self, client, auth):
        assert _reply(client, auth, "post_nothere").status_code == 404
        assert client.get("/api/v1/posts/post_nothere/replies").status_code == 404

    def test_moderation_applies_to_replies(self, client, auth):
        star_id = _create(client, auth)

        response = _reply(client, auth, star_id, "제 번호는 010-1234-5678 이에요")

        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == "personal_info"
        assert client.get(f"/api/v1/posts/{star_id}/replies").json()["total"] == 0

    def test_blocked_words_apply_to_replies(self, client, auth, admin):
        created = client.post(
            "/api/v1/admin/blocked-words", json={"word": "나쁜말"}, headers=admin
        )
        assert created.status_code == 201, created.text
        star_id = _create(client, auth)

        response = _reply(client, auth, star_id, "이건 나쁜말 이에요")

        assert response.status_code == 400
        assert response.json()["detail"]["reason"] == "blocked_word"

    def test_reply_extends_parent_once_per_person(self, client, auth, new_user, sync_redis):
        star_id = _create(client, auth)
        before = sync_redis.ttl(f"post:{star_id}")
        writer = new_user()

        first = _reply(client, writer, star_id).json()
        second = _reply(client, writer, star_id).json()

        gain = settings.star_reply_points * settings.star_seconds_per_point
        assert first["star"]["score"] == settings.star_reply_points
        assert first["star"]["ttl_seconds"] >= before + gain - 2
        assert second["star"]["score"] == settings.star_reply_points  # 같은 사람은 한 번만
        assert second["star"]["planets"] == 2
        # 이야기도 별과 같은 수명을 가집니다.
        assert abs(sync_redis.ttl(f"post:{star_id}:replies") - sync_redis.ttl(f"post:{star_id}")) <= 1

    def test_becomes_system_at_threshold(self, client, auth, new_user):
        star_id = _create(client, auth)
        results = [
            _reply(client, new_user(), star_id, f"이야기 {i}").json()
            for i in range(settings.system_min_planets)
        ]
        assert [r["became_system"] for r in results][-1] is True
        assert not any(r["became_system"] for r in results[:-1])
        assert results[-1]["star"]["is_system"] is True
        assert client.get(f"/api/v1/posts/{star_id}/replies").json()["is_system"] is True

    def test_full_star_is_409(self, client, auth, monkeypatch):
        monkeypatch.setattr(settings, "reply_max_per_star", 2)
        star_id = _create(client, auth)
        assert _reply(client, auth, star_id).status_code == 201
        assert _reply(client, auth, star_id).status_code == 201

        response = _reply(client, auth, star_id)

        assert response.status_code == 409

    def test_blinded_star_refuses_and_hides_replies(self, client, auth, new_user, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 2)
        star_id = _create(client, auth)
        assert _reply(client, auth, star_id).status_code == 201
        for _ in range(2):
            client.post(f"/api/v1/posts/{star_id}/report", headers=new_user())

        assert _reply(client, auth, star_id).status_code == 409
        assert client.get(f"/api/v1/posts/{star_id}/replies").json()["replies"] == []

    def test_reply_rate_limit(self, client, auth, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_reply_per_minute", 1)
        star_id = _create(client, auth)
        assert _reply(client, auth, star_id).status_code == 201
        assert _reply(client, auth, star_id).status_code == 429

    def test_replies_fade_with_star(self, client, auth, sync_redis):
        star_id = _create(client, auth)
        _reply(client, auth, star_id)
        # 별이 사라지면 이야기도 함께 사라집니다 (같은 TTL).
        sync_redis.delete(f"post:{star_id}")
        sync_redis.delete(f"post:{star_id}:replies")

        assert client.get(f"/api/v1/posts/{star_id}/replies").status_code == 404

    def test_support_notice_on_reply(self, client, auth):
        star_id = _create(client, auth)
        response = _reply(client, auth, star_id, "요즘 죽고 싶다는 생각이 들어요")
        assert response.status_code == 201
        assert response.json()["support"] is not None


class TestReplyReactions:
    def test_recommend_once_and_parent_points_once(self, client, auth, new_user):
        star_id = _create(client, auth)
        r1 = _reply(client, auth, star_id, "하나").json()["reply"]["id"]
        r2 = _reply(client, auth, star_id, "둘").json()["reply"]["id"]
        fan = new_user()

        first = client.post(f"/api/v1/posts/{star_id}/replies/{r1}/recommend", headers=fan)
        again = client.post(f"/api/v1/posts/{star_id}/replies/{r1}/recommend", headers=fan)
        other = client.post(f"/api/v1/posts/{star_id}/replies/{r2}/recommend", headers=fan)

        assert first.json()["success"] is True
        assert first.json()["recommendations"] == 1
        assert again.json()["duplicate"] is True
        assert other.json()["success"] is True
        star = client.get(f"/api/v1/posts/{star_id}").json()
        # 이야기 쓰기 점수(작성자 한 번) + 이야기 공감 점수(공감한 사람 한 번)
        assert star["score"] == settings.star_reply_points + settings.star_reply_like_points

    def test_unknown_reply_is_404(self, client, auth):
        star_id = _create(client, auth)
        response = client.post(
            f"/api/v1/posts/{star_id}/replies/reply_nothere/recommend", headers=auth
        )
        assert response.status_code == 404

    def test_report_blinds_reply(self, client, auth, new_user, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 2)
        star_id = _create(client, auth)
        reply_id = _reply(client, auth, star_id, "가릴 이야기").json()["reply"]["id"]

        client.post(f"/api/v1/posts/{star_id}/replies/{reply_id}/report", headers=new_user())
        second = client.post(
            f"/api/v1/posts/{star_id}/replies/{reply_id}/report", headers=new_user()
        ).json()

        assert second["status"] == "blinded"
        listed = client.get(f"/api/v1/posts/{star_id}/replies").json()["replies"]
        assert listed[0]["status"] == "blinded"
        assert listed[0]["content"] == ""
        blocked = client.post(
            f"/api/v1/posts/{star_id}/replies/{reply_id}/recommend", headers=new_user()
        ).json()
        assert blocked["success"] is False


class TestPermanentStarReplies:
    def test_replies_move_with_promoted_star(self, client, auth, new_user, star_store):
        star_id = _create(client, auth)
        reply_id = _reply(client, auth, star_id, "함께 남을 이야기").json()["reply"]["id"]
        fan = new_user()
        client.post(f"/api/v1/posts/{star_id}/replies/{reply_id}/recommend", headers=fan)

        promoted = _make_permanent(client, star_id, new_user)

        assert promoted["is_permanent"] is True
        listed = client.get(f"/api/v1/posts/{star_id}/replies").json()
        assert listed["total"] == 1
        assert listed["replies"][0]["status"] == "permanent"
        assert listed["replies"][0]["recommendations"] == 1
        star = client.get(f"/api/v1/posts/{star_id}").json()
        assert star["status"] == "permanent"
        assert star["planets"] == 1
        # 옮겨진 공감 기록 덕분에 같은 사람은 다시 공감할 수 없습니다.
        again = client.post(
            f"/api/v1/posts/{star_id}/replies/{reply_id}/recommend", headers=fan
        ).json()
        assert again["duplicate"] is True

    def test_reply_to_permanent_star(self, client, auth, new_user):
        star_id = _create(client, auth)
        _make_permanent(client, star_id, new_user)

        response = _reply(client, auth, star_id, "영원한 별에 쓰는 이야기")

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["reply"]["status"] == "permanent"
        assert body["star"]["status"] == "permanent"
        assert body["star"]["planets"] == 1
        listed = client.get("/api/v1/posts/permanent").json()["posts"]
        assert listed[0]["planets"] == 1

        reply_id = body["reply"]["id"]
        liked = client.post(
            f"/api/v1/posts/{star_id}/replies/{reply_id}/recommend", headers=new_user()
        ).json()
        assert liked["success"] is True and liked["recommendations"] == 1

    def test_reply_can_promote_parent(self, client, auth, new_user, monkeypatch):
        monkeypatch.setattr(settings, "star_permanent_score", settings.star_reply_points)
        star_id = _create(client, auth)

        response = _reply(client, auth, star_id, "마지막 한 점")

        assert response.status_code == 201
        assert response.json()["star"]["status"] == "permanent"
        assert response.json()["reply"]["status"] == "permanent"
        listed = client.get(f"/api/v1/posts/{star_id}/replies").json()
        assert listed["total"] == 1

    @pytest.mark.asyncio
    async def test_migration_is_idempotent(self, redis_client, star_store):
        service = RedisService(redis_client)
        post = await service.create_post("별", tags=[], author_id="anon_a")
        reply = ss.reply_record(post["id"], "이야기", "anon_b")
        assert (await ss.create_reply(redis_client, reply)).code == ss.OK
        await redis_client.hset(f"post:{post['id']}", "status", "permanent")
        await redis_client.zadd("posts:promote", {post["id"]: 1})

        assert await migrate_promoted(service, star_store) == 1
        replies, _ = await ss.load_replies_for_promotion(redis_client, post["id"])
        assert replies == []
        await star_store.save_replies(post["id"], [{**reply, "recommendations": 0,
                                                    "reports": 0, "status": "permanent"}], [])
        assert len(await star_store.list_replies(post["id"])) == 1


class TestLinks:
    def _system(self, client, author, new_user, content):
        star_id = _create(client, author, content)
        _make_system(client, new_user, star_id)
        return star_id

    def _link(self, client, a, b, keeper_a, keeper_b):
        req = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=keeper_a)
        assert req.status_code == 200, req.text
        acc = client.post(f"/api/v1/posts/{b}/links/{a}/accept", headers=keeper_b)
        assert acc.status_code == 200, acc.text
        return acc.json()

    def test_request_then_accept(self, client, new_user):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "행성계 하나")
        b = self._system(client, bob, new_user, "행성계 둘")

        req = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        assert req.json()["state"] == "requested"
        assert client.get("/api/v1/cosmos").json()["links"] == []
        mine = client.get(f"/api/v1/posts/{a}/links", headers=alice).json()
        assert mine["is_keeper"] is True
        assert [(i["star"]["id"], i["state"]) for i in mine["links"]] == [(b, "outgoing")]
        theirs = client.get(f"/api/v1/posts/{b}/links", headers=bob).json()
        assert [(i["star"]["id"], i["state"]) for i in theirs["links"]] == [(a, "incoming")]
        # 별지기가 아니면 요청은 보이지 않습니다.
        public = client.get(f"/api/v1/posts/{b}/links").json()
        assert public["is_keeper"] is False and public["links"] == []

        accepted = client.post(f"/api/v1/posts/{b}/links/{a}/accept", headers=bob).json()

        assert accepted["state"] == "linked" and accepted["newly_linked"] is True
        cosmos = client.get("/api/v1/cosmos").json()
        assert cosmos["links"] == [{"a": min(a, b), "b": max(a, b)}]
        assert cosmos["galaxies"] == []  # 행성계 2개는 아직 은하가 아님
        public = client.get(f"/api/v1/posts/{b}/links").json()
        assert [i["state"] for i in public["links"]] == ["linked"]

    def test_only_keepers_can_request_or_accept(self, client, new_user):
        alice, bob, stranger = new_user(), new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")

        assert client.post(
            f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=stranger
        ).status_code == 403
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)
        # 요청한 쪽은 자기 요청을 받아들일 수 없고, 남도 받아들일 수 없습니다.
        assert client.post(f"/api/v1/posts/{b}/links/{a}/accept", headers=alice).status_code == 403
        assert client.post(f"/api/v1/posts/{b}/links/{a}/accept", headers=stranger).status_code == 403
        assert client.post(f"/api/v1/posts/{a}/links/{b}/accept", headers=alice).status_code == 404

    def test_top_story_writer_is_keeper(self, client, new_user):
        alice, bob, writer = new_user(), new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        reply_id = _reply(client, writer, a, "중심 이야기").json()["reply"]["id"]
        assert client.post(
            f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=writer
        ).status_code == 403

        client.post(f"/api/v1/posts/{a}/replies/{reply_id}/recommend", headers=new_user())

        response = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=writer)
        assert response.status_code == 200
        assert client.get(f"/api/v1/posts/{a}/links", headers=writer).json()["is_keeper"] is True

    def test_mutual_requests_link_at_once(self, client, new_user):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        response = client.post(f"/api/v1/posts/{b}/links", json={"target_id": a}, headers=bob)

        assert response.json()["state"] == "linked"
        assert response.json()["newly_linked"] is True
        again = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)
        assert again.json()["state"] == "linked" and again.json()["newly_linked"] is False

    def test_repeat_request_is_noop(self, client, new_user):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        again = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        assert again.json()["state"] == "requested"
        assert "이미" in again.json()["message"]

    def test_decline_and_unlink(self, client, new_user):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        declined = client.delete(f"/api/v1/posts/{b}/links/{a}", headers=bob)

        assert declined.status_code == 204
        assert client.get(f"/api/v1/posts/{a}/links", headers=alice).json()["links"] == []
        self._link(client, a, b, alice, bob)
        assert client.delete(f"/api/v1/posts/{a}/links/{b}", headers=new_user()).status_code == 403
        assert client.delete(f"/api/v1/posts/{a}/links/{b}", headers=alice).status_code == 204
        assert client.get("/api/v1/cosmos").json()["links"] == []
        assert client.delete(f"/api/v1/posts/{a}/links/{b}", headers=alice).status_code == 404

    def test_only_systems_can_link(self, client, new_user):
        alice = new_user()
        a = self._system(client, alice, new_user, "행성계")
        b = _create(client, new_user(), "그냥 별")

        response = client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        assert response.status_code == 409

    def test_self_and_unknown(self, client, new_user):
        alice = new_user()
        a = self._system(client, alice, new_user, "하나")
        assert client.post(
            f"/api/v1/posts/{a}/links", json={"target_id": a}, headers=alice
        ).status_code == 400
        assert client.post(
            f"/api/v1/posts/{a}/links", json={"target_id": "post_nothere"}, headers=alice
        ).status_code == 404

    def test_galaxy_forms_from_three_linked_systems(self, client, new_user):
        keepers = [new_user() for _ in range(3)]
        ids = [self._system(client, k, new_user, f"행성계 {i}") for i, k in enumerate(keepers)]
        self._link(client, ids[0], ids[1], keepers[0], keepers[1])
        self._link(client, ids[1], ids[2], keepers[1], keepers[2])

        cosmos = client.get("/api/v1/cosmos").json()

        assert len(cosmos["galaxies"]) == 1
        galaxy = cosmos["galaxies"][0]
        assert galaxy["star_ids"] == sorted(ids)
        assert galaxy["id"] == f"galaxy_{min(ids)}"

    def test_links_per_star_cap(self, client, new_user, monkeypatch):
        monkeypatch.setattr(settings, "galaxy_max_links_per_star", 1)
        alice = new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, new_user(), new_user, "둘")
        c = self._system(client, new_user(), new_user, "셋")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        response = client.post(f"/api/v1/posts/{a}/links", json={"target_id": c}, headers=alice)

        assert response.status_code == 409

    def test_faded_star_drops_links(self, client, new_user, sync_redis):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        self._link(client, a, b, alice, bob)
        for key in (f"post:{a}", f"post:{a}:replies", f"post:{a}:acts"):
            sync_redis.delete(key)

        cosmos = client.get("/api/v1/cosmos").json()

        assert cosmos["links"] == []
        assert sync_redis.smembers("links:all") == set()
        assert sync_redis.exists(f"links:of:{b}") == 0

    def test_blinded_star_drops_links(self, client, new_user, sync_redis, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 2)
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)
        for _ in range(2):
            client.post(f"/api/v1/posts/{a}/report", headers=new_user())

        assert sync_redis.smembers("links:all") == set()

    def test_suggestions_rank_similar_stories(self, client, new_user):
        a = self._system(client, new_user(), new_user, "고양이 키우는 이야기")
        similar = _create(client, new_user(), "우리 고양이 자랑")
        _make_system(client, new_user, similar)
        other = _create(client, new_user(), "오늘 주식 시장")
        _make_system(client, new_user, other)
        _create(client, new_user(), "고양이 별 (행성계 아님)")

        found = client.get(f"/api/v1/posts/{a}/links/suggestions").json()["suggestions"]

        ids = [item["star"]["id"] for item in found]
        assert ids[0] == similar
        assert other in ids
        assert len(ids) == 2
        assert found[0]["similarity"] > found[1]["similarity"]

    def test_suggestions_skip_connected(self, client, new_user):
        alice, bob = new_user(), new_user()
        a = self._system(client, alice, new_user, "하나")
        b = self._system(client, bob, new_user, "둘")
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=alice)

        found = client.get(f"/api/v1/posts/{a}/links/suggestions").json()["suggestions"]

        assert found == []

    def test_cosmos_empty(self, client):
        cosmos = client.get("/api/v1/cosmos").json()
        assert cosmos["links"] == [] and cosmos["galaxies"] == []
        assert cosmos["galaxy_min_systems"] == settings.galaxy_min_systems

    def test_bigrams_match_korean_endings(self):
        assert ss.similarity(ss.bigrams("고양이가 좋아"), ss.bigrams("고양이를 좋아해")) > 0.3
        assert ss.similarity(ss.bigrams("고양이"), ss.bigrams("주식")) == 0


class TestEngagementKeepsRepliesAlive:
    @pytest.mark.asyncio
    async def test_recommend_extends_replies_ttl(self, redis_client):
        service = RedisService(redis_client)
        post = await service.create_post("별", tags=[], author_id="anon_a")
        await ss.create_reply(redis_client, ss.reply_record(post["id"], "이야기", "anon_a"))
        before = await redis_client.ttl(f"post:{post['id']}:replies")

        await service.recommend_post(post["id"], "anon_b")

        after = await redis_client.ttl(f"post:{post['id']}:replies")
        assert after >= before + settings.star_recommend_points * settings.star_seconds_per_point - 2
        assert abs(after - await redis_client.ttl(f"post:{post['id']}")) <= 1

    @pytest.mark.asyncio
    async def test_remove_links_of(self, redis_client):
        await ss.request_link(redis_client, "post_a", "post_b", "anon_1")
        await ss.request_link(redis_client, "post_c", "post_a", "anon_2")

        assert await ss.remove_links_of(redis_client, "post_a") is True

        assert await redis_client.smembers("links:all") == set()
        assert await redis_client.smembers("links:of:post_b") == set()
        assert await ss.remove_links_of(redis_client, "post_a") is False


class TestAdminReplies:
    def test_admin_sees_and_deletes_reply(self, client, auth, admin, new_user, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 1)
        star_id = _create(client, auth)
        reply_id = _reply(client, auth, star_id, "지울 이야기").json()["reply"]["id"]
        client.post(f"/api/v1/posts/{star_id}/replies/{reply_id}/report", headers=new_user())

        listed = client.get(f"/api/v1/admin/stars/{star_id}/replies", headers=admin).json()
        assert listed[0]["content"] == "지울 이야기"  # 가려졌어도 관리자는 봅니다
        assert listed[0]["status"] == "blinded"

        deleted = client.delete(f"/api/v1/admin/stars/{star_id}/replies/{reply_id}", headers=admin)
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/posts/{star_id}/replies").json()["total"] == 0
        assert client.get(f"/api/v1/posts/{star_id}").json()["planets"] == 0
        again = client.delete(f"/api/v1/admin/stars/{star_id}/replies/{reply_id}", headers=admin)
        assert again.status_code == 404

    def test_admin_deletes_permanent_reply(self, client, auth, admin, new_user):
        star_id = _create(client, auth)
        _make_permanent(client, star_id, new_user)
        reply_id = _reply(client, auth, star_id).json()["reply"]["id"]

        deleted = client.delete(f"/api/v1/admin/stars/{star_id}/replies/{reply_id}", headers=admin)

        assert deleted.status_code == 204
        assert client.get(f"/api/v1/posts/{star_id}").json()["planets"] == 0

    def test_replies_need_admin(self, client, auth):
        star_id = _create(client, auth)
        assert client.get(f"/api/v1/admin/stars/{star_id}/replies").status_code == 401

    def test_deleting_star_removes_replies_and_links(self, client, auth, admin, new_user, sync_redis):
        a = _create(client, auth)
        b = _create(client, auth)
        _make_system(client, new_user, a)
        _make_system(client, new_user, b)
        client.post(f"/api/v1/posts/{a}/links", json={"target_id": b}, headers=auth)

        assert client.delete(f"/api/v1/admin/stars/{a}", headers=admin).status_code == 204

        assert sync_redis.exists(f"post:{a}:replies") == 0
        assert sync_redis.smembers("links:all") == set()
