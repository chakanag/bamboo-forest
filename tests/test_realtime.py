"""
실시간 갱신(SSE) 테스트

- API가 별의 탄생·밝기 변화·영구 승격·블라인드·소멸·태그를 Redis 채널에 발행
- EventHub: 채널 메시지를 구독자들에게 나눔, 잘못된 메시지 버림, 상한, 느린 구독자
- SSE 스트림 형식과 /api/v1/stream 엔드포인트
"""

import asyncio
import json

import fakeredis
import pytest

from app.core.config import get_settings
from app.main import app
from app.services import events
from app.services.events import (
    CHANNEL,
    EventHub,
    HubFull,
    format_sse,
    get_event_hub,
    make_event,
    sse_stream,
)
from app.services.redis_service import RedisService

settings = get_settings()
PERMANENT_RECS = settings.star_permanent_score // settings.star_recommend_points


@pytest.fixture
def channel(sync_redis):
    """stars:events 채널을 엿듣고, 지금까지 온 이벤트를 돌려주는 함수"""
    pubsub = sync_redis.pubsub()
    pubsub.subscribe(CHANNEL)

    def _drain() -> list[dict]:
        out = []
        while True:
            message = pubsub.get_message(timeout=0.01)
            if message is None:
                break
            if message["type"] == "message":
                out.append(json.loads(message["data"]))
        return out

    yield _drain
    pubsub.close()


def _create(client, auth, content="별 하나"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


def _types(evts):
    return [e["type"] for e in evts]


class TestPublishing:
    def test_born_carries_whole_star(self, client, auth, channel):
        star = _create(client, auth)
        evts = channel()
        born = [e for e in evts if e["type"] == events.STAR_BORN]
        assert len(born) == 1
        data = born[0]["data"]
        assert data["id"] == star["id"]
        assert data["content"] == "별 하나"
        assert data["ttl_seconds"] == settings.post_default_ttl
        assert "author_id" not in data  # 익명 ID는 내보내지 않음

    def test_ai_tags_are_published(self, client, auth, channel):
        star = _create(client, auth)
        tagged = [e for e in channel() if e["type"] == events.STAR_UPDATED]
        assert tagged == [
            {"type": events.STAR_UPDATED, "data": {"id": star["id"], "tags": ["일상", "감성"]}}
        ]

    def test_recommend_publishes_update_once_per_user(self, client, auth, new_user, channel):
        star = _create(client, auth)
        channel()
        user = new_user()
        client.post(f"/api/v1/posts/{star['id']}/recommend", headers=user)
        client.post(f"/api/v1/posts/{star['id']}/recommend", headers=user)  # 중복
        evts = channel()
        assert _types(evts) == [events.STAR_UPDATED]
        data = evts[0]["data"]
        assert data["id"] == star["id"]
        assert data["recommendations"] == 1
        assert data["score"] == settings.star_recommend_points
        assert data["ttl_seconds"] > settings.post_default_ttl
        assert data["expires_at"]

    def test_view_with_token_publishes_update(self, client, auth, new_user, channel):
        star = _create(client, auth)
        channel()
        client.get(f"/api/v1/posts/{star['id']}")  # 토큰 없음: 세지 않음
        client.get(f"/api/v1/posts/{star['id']}", headers=new_user())
        evts = channel()
        assert _types(evts) == [events.STAR_UPDATED]
        assert evts[0]["data"]["views"] == 1

    def test_promotion_publishes_permanent_star(self, client, auth, new_user, channel):
        star = _create(client, auth)
        channel()
        for _ in range(PERMANENT_RECS):
            client.post(f"/api/v1/posts/{star['id']}/recommend", headers=new_user())
        evts = channel()
        assert _types(evts) == [events.STAR_UPDATED] * (PERMANENT_RECS - 1) + [
            events.STAR_PERMANENT
        ]
        permanent = evts[-1]["data"]
        assert permanent["id"] == star["id"]
        assert permanent["status"] == "permanent"
        assert permanent["content"] == "별 하나"
        assert permanent["brightness"] == 1.0

        # 영원히 남는 별에 대한 공감도 알립니다.
        client.post(f"/api/v1/posts/{star['id']}/recommend", headers=new_user())
        more = channel()
        assert _types(more) == [events.STAR_UPDATED]
        assert more[0]["data"]["recommendations"] == PERMANENT_RECS + 1

    def test_reports_and_blind(self, client, auth, new_user, channel, monkeypatch):
        monkeypatch.setattr(settings, "report_blind_threshold", 2)
        star = _create(client, auth)
        channel()
        client.post(f"/api/v1/posts/{star['id']}/report", headers=new_user())
        client.post(f"/api/v1/posts/{star['id']}/report", headers=new_user())
        evts = channel()
        assert _types(evts) == [events.STAR_UPDATED, events.STAR_BLINDED]
        assert evts[0]["data"] == {"id": star["id"], "reports": 1}
        assert evts[1]["data"] == {"id": star["id"]}

    def test_rejected_post_publishes_nothing(self, client, auth, channel):
        response = client.post(
            "/api/v1/posts/", json={"content": "010-1234-5678"}, headers=auth
        )
        assert response.status_code == 400
        assert channel() == []

    async def test_cleanup_returns_faded_ids(self, redis_client):
        service = RedisService(redis_client)
        star = await service.create_post("곧 사라질 별", tags=[])
        await redis_client.delete(f"post:{star['id']}")  # 만료 흉내
        await redis_client.zadd("posts:expiring", {star["id"]: 0})
        assert await service.cleanup_expired_indexes() == [star["id"]]
        assert await service.cleanup_expired_indexes() == []

    async def test_publish_failure_is_swallowed(self):
        class Broken:
            async def publish(self, *args):
                raise ConnectionError("down")

        await events.publish(Broken(), events.STAR_FADED, {"id": "x"})  # 예외 없음


class TestHub:
    def test_dispatch_to_all_subscribers(self):
        hub = EventHub(max_clients=10)
        a, b = hub.subscribe(), hub.subscribe()
        hub.handle_message(json.dumps(make_event(events.STAR_FADED, {"id": "x"})))
        assert a.queue.get_nowait()["data"] == {"id": "x"}
        assert b.queue.get_nowait()["type"] == events.STAR_FADED

    @pytest.mark.parametrize(
        "raw",
        [
            "not json",
            b"\xff\xfe",
            json.dumps([1, 2]),
            json.dumps({"type": "unknown", "data": {}}),
            json.dumps({"type": events.STAR_BORN, "data": "string"}),
        ],
    )
    def test_ignores_bad_messages(self, raw):
        hub = EventHub()
        sub = hub.subscribe()
        hub.handle_message(raw)
        assert sub.queue.empty()

    def test_max_clients(self):
        hub = EventHub(max_clients=1)
        sub = hub.subscribe()
        with pytest.raises(HubFull):
            hub.subscribe()
        hub.unsubscribe(sub)
        hub.subscribe()

    def test_slow_subscriber_gets_resync(self):
        hub = EventHub(queue_size=2)
        sub = hub.subscribe()
        for i in range(3):
            hub.dispatch(make_event(events.STAR_FADED, {"id": str(i)}))
        assert sub.queue.qsize() == 1
        assert sub.queue.get_nowait()["type"] == events.RESYNC

    async def test_stop_ends_streams(self):
        hub = EventHub()
        sub = hub.subscribe()
        await hub.stop()
        assert await sub.get() is None
        with pytest.raises(HubFull):
            hub.subscribe()

    async def test_relays_redis_channel(self, fake_server):
        async def factory():
            return fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)

        hub = EventHub(factory)
        sub = hub.subscribe()
        hub.start()
        try:
            publisher = await factory()
            for _ in range(50):  # 구독이 붙을 때까지 잠깐 기다림
                if await publisher.pubsub_numsub(CHANNEL) == [(CHANNEL, 1)]:
                    break
                await asyncio.sleep(0.02)
            await events.publish(publisher, events.STAR_FADED, {"id": "gone"})
            event = await asyncio.wait_for(sub.get(), timeout=2)
            assert event == make_event(events.STAR_FADED, {"id": "gone"})
        finally:
            await hub.stop()


async def _collect(gen, n):
    out = []
    async for chunk in gen:
        out.append(chunk)
        if len(out) >= n:
            break
    return out


class TestSseStream:
    def test_format(self):
        text = format_sse(make_event(events.STAR_BORN, {"id": "a", "content": "안녕"}))
        assert text == 'event: star.born\ndata: {"id": "a", "content": "안녕"}\n\n'

    async def test_stream_sends_events_and_ends(self):
        hub = EventHub()
        sub = hub.subscribe()
        sub.offer(make_event(events.STAR_FADED, {"id": "x"}))
        sub.offer(None)

        async def connected():
            return False

        chunks = [c async for c in sse_stream(sub, hub, 5, connected)]
        assert chunks[0] == "retry: 5000\n\n"
        assert chunks[1].startswith("event: ready\n")
        assert chunks[2] == 'event: star.faded\ndata: {"id": "x"}\n\n'
        assert len(chunks) == 3
        assert hub.client_count == 0  # 끝나면 구독을 풂

    async def test_heartbeat_and_disconnect(self):
        hub = EventHub()
        sub = hub.subscribe()
        state = {"calls": 0}

        async def disconnected():
            state["calls"] += 1
            return state["calls"] > 1  # 첫 확인에는 연결됨, 두 번째에 끊김

        chunks = [c async for c in sse_stream(sub, hub, 0.01, disconnected)]
        assert chunks[2:] == [": ping\n\n"]
        assert hub.client_count == 0


class TestStreamEndpoint:
    @pytest.fixture
    def hub(self):
        hub = EventHub(max_clients=1)
        app.dependency_overrides[get_event_hub] = lambda: hub
        yield hub
        app.dependency_overrides.pop(get_event_hub, None)

    def test_streams_event_stream(self, client, hub, monkeypatch):
        real_subscribe = hub.subscribe

        def subscribe_then_close(owner=None):
            sub = real_subscribe(owner)
            sub.offer(make_event(events.STAR_FADED, {"id": "x"}))
            sub.offer(None)  # 스트림을 끝내 테스트가 멈추지 않게 함
            return sub

        monkeypatch.setattr(hub, "subscribe", subscribe_then_close)
        response = client.get("/api/v1/stream")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        assert "event: ready" in response.text
        assert 'event: star.faded\ndata: {"id": "x"}' in response.text

    def test_full_hub_is_503(self, client, hub):
        hub.subscribe()
        response = client.get("/api/v1/stream")
        assert response.status_code == 503
        assert response.headers["retry-after"] == "30"

    def test_connect_rate_limit(self, client, hub, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_stream_per_minute", 1)
        hub.max_clients = 0  # 상한 없음
        hub.subscribe = lambda owner=None: _closed_sub(hub)
        assert client.get("/api/v1/stream").status_code == 200
        assert client.get("/api/v1/stream").status_code == 429


def _closed_sub(hub):
    sub = EventHub.subscribe(hub)
    sub.offer(None)
    return sub
