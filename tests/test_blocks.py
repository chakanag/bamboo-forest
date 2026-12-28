"""
사용자 차단 테스트 ("이 별을 쓴 사람 글 안 보기")

- 차단하면 그 사람의 별이 목록·랭킹·영원히 남는 별·실시간 스트림에서 빠짐
- 다른 사용자, 토큰 없는 요청에는 영향 없음
- 내 별은 차단 불가, 없는 별은 404, 같은 사람 두 번 차단은 already_blocked
- 차단 수 조회와 모두 풀기
- 응답에 작성자 정보가 실리지 않음
"""

import pytest

from app.core.config import get_settings
from app.main import app
from app.services import block_store, events
from app.services.events import EventHub, get_event_hub, make_event, sse_stream
from app.services.lifecycle import migrate_promoted
from app.services.redis_service import RedisService

settings = get_settings()
PERMANENT_RECS = settings.star_permanent_score // settings.star_recommend_points


def _post(client, headers, content):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _ids(response):
    assert response.status_code == 200, response.text
    body = response.json()
    posts = body["posts"] if isinstance(body, dict) else body
    return [p["id"] for p in posts]


@pytest.fixture
def people(client, new_user):
    """나(me), 차단할 사람(troll), 다른 사람(other)의 헤더와 별 하나씩"""
    me, troll, other = new_user(), new_user(), new_user()
    return {
        "me": me,
        "troll": troll,
        "other": other,
        "troll_star": _post(client, troll, "트롤의 별"),
        "troll_star2": _post(client, troll, "트롤의 두 번째 별"),
        "other_star": _post(client, other, "다른 사람의 별"),
        "my_star": _post(client, me, "내 별"),
    }


class TestBlockEndpoint:
    def test_block_hides_author_everywhere_for_me(self, client, people):
        me = people["me"]
        response = client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=me)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["success"] is True
        assert body["blocked_count"] == 1
        assert "author" not in str(body)

        listed = _ids(client.get("/api/v1/posts/", headers=me))
        assert people["troll_star"] not in listed
        assert people["troll_star2"] not in listed  # 같은 사람의 다른 별도 가림
        assert people["other_star"] in listed
        assert people["my_star"] in listed

        total = client.get("/api/v1/posts/", headers=me).json()["total"]
        assert total == 2

        ranking = _ids(client.get("/api/v1/posts/ranking/views", headers=me))
        assert people["troll_star"] not in ranking
        assert people["other_star"] in ranking

    def test_others_and_anonymous_readers_unaffected(self, client, people):
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])
        assert people["troll_star"] in _ids(client.get("/api/v1/posts/", headers=people["other"]))
        assert people["troll_star"] in _ids(client.get("/api/v1/posts/"))

    def test_detail_still_opens(self, client, people):
        """공유 링크로 직접 연 별은 그대로 열립니다(목록에서만 뺌)."""
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])
        assert client.get(f"/api/v1/posts/{people['troll_star']}").status_code == 200

    def test_cannot_block_myself(self, client, people):
        response = client.post(f"/api/v1/posts/{people['my_star']}/block", headers=people["me"])
        assert response.status_code == 400

    def test_unknown_star_is_404(self, client, auth):
        assert client.post("/api/v1/posts/post_nope/block", headers=auth).status_code == 404

    def test_needs_token(self, client, people):
        assert client.post(f"/api/v1/posts/{people['troll_star']}/block").status_code == 401

    def test_second_block_of_same_person(self, client, people):
        me = people["me"]
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=me)
        again = client.post(f"/api/v1/posts/{people['troll_star2']}/block", headers=me)
        assert again.status_code == 200
        assert again.json()["already_blocked"] is True
        assert again.json()["blocked_count"] == 1

    def test_count_and_clear(self, client, people):
        me = people["me"]
        assert client.get("/api/v1/blocks", headers=me).json() == {"blocked_count": 0}
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=me)
        client.post(f"/api/v1/posts/{people['other_star']}/block", headers=me)
        assert client.get("/api/v1/blocks", headers=me).json() == {"blocked_count": 2}

        cleared = client.delete("/api/v1/blocks", headers=me)
        assert cleared.json() == {"cleared": 2}
        assert people["troll_star"] in _ids(client.get("/api/v1/posts/", headers=me))

    def test_block_list_has_cap(self, client, people, sync_redis, monkeypatch):
        monkeypatch.setattr(block_store, "MAX_BLOCKS", 1)
        me = people["me"]
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=me)
        response = client.post(f"/api/v1/posts/{people['other_star']}/block", headers=me)
        assert response.status_code == 400

    def test_block_list_expires(self, client, people, sync_redis):
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])
        keys = sync_redis.keys("blocks:*")
        assert len(keys) == 1
        assert 0 < sync_redis.ttl(keys[0]) <= block_store.BLOCK_TTL_SECONDS


class TestPermanentStars:
    async def test_blocked_permanent_star_hidden(
        self, client, new_user, people, redis_client, star_store
    ):
        star_id = people["troll_star"]
        for _ in range(PERMANENT_RECS):
            client.post(f"/api/v1/posts/{star_id}/recommend", headers=new_user())
        await migrate_promoted(RedisService(redis_client), star_store, [star_id])
        assert star_id in _ids(client.get("/api/v1/posts/permanent", headers=people["me"]))

        # Redis에서 옮겨 간 뒤에도 저장소의 작성자로 차단됩니다.
        response = client.post(f"/api/v1/posts/{star_id}/block", headers=people["me"])
        assert response.status_code == 200, response.text
        listed = client.get("/api/v1/posts/permanent", headers=people["me"]).json()
        assert star_id not in [p["id"] for p in listed["posts"]]
        assert listed["total"] == 0
        assert star_id in _ids(client.get("/api/v1/posts/permanent"))


class TestStreamFilter:
    async def test_allow_drops_events(self):
        hub = EventHub()
        sub = hub.subscribe()
        sub.offer(make_event(events.STAR_BORN, {"id": "bad"}))
        sub.offer(make_event(events.STAR_BORN, {"id": "good"}))
        sub.offer(None)

        async def connected():
            return False

        async def allow(event):
            return event["data"]["id"] != "bad"

        chunks = [c async for c in sse_stream(sub, hub, 5, connected, allow)]
        text = "".join(chunks)
        assert '"bad"' not in text
        assert '"good"' in text

    async def test_allow_error_still_sends(self):
        hub = EventHub()
        sub = hub.subscribe()
        sub.offer(make_event(events.STAR_FADED, {"id": "x"}))
        sub.offer(None)

        async def connected():
            return False

        async def broken(event):
            raise RuntimeError("boom")

        chunks = [c async for c in sse_stream(sub, hub, 5, connected, broken)]
        assert any('"x"' in c for c in chunks)

    @pytest.fixture
    def hub(self):
        hub = EventHub(max_clients=5)
        app.dependency_overrides[get_event_hub] = lambda: hub
        yield hub
        app.dependency_overrides.pop(get_event_hub, None)

    def test_stream_with_token_skips_blocked_author(self, client, people, hub, monkeypatch):
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])
        real_subscribe = hub.subscribe

        def subscribe_then_close(owner=None):
            sub = real_subscribe(owner)
            sub.offer(make_event(events.STAR_BORN, {"id": people["troll_star2"]}))
            sub.offer(make_event(events.STAR_BORN, {"id": people["other_star"]}))
            sub.offer(make_event(events.STAR_UPDATED, {"id": people["troll_star"], "views": 1}))
            sub.offer(None)
            return sub

        monkeypatch.setattr(hub, "subscribe", subscribe_then_close)
        mine = client.get("/api/v1/stream", headers=people["me"]).text
        assert people["troll_star2"] not in mine
        assert people["other_star"] in mine
        assert "star.updated" in mine  # 갱신 이벤트는 그대로 (내 화면에 없는 별이라 무시됨)

        anonymous = client.get("/api/v1/stream").text
        assert people["troll_star2"] in anonymous


class TestStories:
    """별에 이어 쓴 이야기(행성)에도 차단이 적용됩니다."""

    def _reply(self, client, headers, star_id, content):
        response = client.post(
            f"/api/v1/posts/{star_id}/replies", json={"content": content}, headers=headers
        )
        assert response.status_code == 201, response.text
        return response.json()["reply"]["id"]

    def test_blocked_author_stories_hidden_for_me_only(self, client, people):
        star_id = people["other_star"]
        self._reply(client, people["troll"], star_id, "트롤의 이야기")
        self._reply(client, people["other"], star_id, "다른 사람의 이야기")
        client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])

        mine = client.get(f"/api/v1/posts/{star_id}/replies", headers=people["me"]).json()
        assert [r["content"] for r in mine["replies"]] == ["다른 사람의 이야기"]
        everyone = client.get(f"/api/v1/posts/{star_id}/replies").json()
        assert len(everyone["replies"]) == 2
        assert mine["is_system"] == everyone["is_system"]

    def test_block_from_a_story(self, client, people):
        star_id = people["other_star"]
        reply_id = self._reply(client, people["troll"], star_id, "트롤의 이야기")
        response = client.post(
            f"/api/v1/posts/{star_id}/replies/{reply_id}/block", headers=people["me"]
        )
        assert response.status_code == 200, response.text
        assert response.json()["blocked_count"] == 1
        listed = _ids(client.get("/api/v1/posts/", headers=people["me"]))
        assert people["troll_star"] not in listed  # 이야기에서 차단해도 그 사람의 별까지 가림

    def test_story_block_errors(self, client, people):
        star_id = people["other_star"]
        mine = self._reply(client, people["me"], star_id, "내 이야기")
        assert (
            client.post(
                f"/api/v1/posts/{star_id}/replies/{mine}/block", headers=people["me"]
            ).status_code
            == 400
        )
        assert (
            client.post(
                f"/api/v1/posts/{star_id}/replies/reply_nope/block", headers=people["me"]
            ).status_code
            == 404
        )

    def test_stream_skips_blocked_author_story(self, client, people, monkeypatch):
        hub = EventHub(max_clients=5)
        app.dependency_overrides[get_event_hub] = lambda: hub
        try:
            star_id = people["other_star"]
            reply_id = self._reply(client, people["troll"], star_id, "트롤의 이야기")
            ok_id = self._reply(client, people["other"], star_id, "다른 이야기")
            client.post(f"/api/v1/posts/{people['troll_star']}/block", headers=people["me"])
            real_subscribe = hub.subscribe

            def subscribe_then_close(owner=None):
                sub = real_subscribe(owner)
                sub.offer(make_event(events.REPLY_BORN, {"id": reply_id, "star_id": star_id}))
                sub.offer(make_event(events.REPLY_BORN, {"id": ok_id, "star_id": star_id}))
                sub.offer(None)
                return sub

            monkeypatch.setattr(hub, "subscribe", subscribe_then_close)
            mine = client.get("/api/v1/stream", headers=people["me"]).text
            assert reply_id not in mine
            assert ok_id in mine
        finally:
            app.dependency_overrides.pop(get_event_hub, None)
