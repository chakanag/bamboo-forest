"""
입력값과 상한

- 주소의 ID 모양, 쪽 번호, 요청 본문 크기, 토큰 글자
- 이야기(행성)에도 적용되는 네트워크당 상한, 동시에 온 반응
- 별지기 판정, 실시간 구독 자리, IPv6 묶음
- 개인정보 패턴의 글자 변형
"""

import asyncio

import pytest

from app.api.deps import client_ip_hash
from app.api.endpoints.systems import NETWORK_REPLY_RECOMMEND, NETWORK_REPLY_REPORT, OWN_REPLY
from app.core.anon import hash_ip
from app.core.body_limit import BodyLimitMiddleware
from app.core.config import get_settings
from app.services import ip_quota
from app.services import star_systems as ss
from app.services.events import EventHub, HubFull
from app.services.moderation import find_personal_info

settings = get_settings()


def _star(client, auth, content="별"):
    r = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _reply(client, auth, star_id, content="이야기"):
    r = client.post(f"/api/v1/posts/{star_id}/replies", json={"content": content}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()["reply"]["id"]


def _from(ip, headers=None):
    return {**(headers or {}), "X-Forwarded-For": ip}


@pytest.fixture
def ip_limits(monkeypatch):
    monkeypatch.setattr(settings, "trust_forwarded_for", True)
    for kind in ("view", "recommend", "report", "reply"):
        monkeypatch.setattr(settings, f"reaction_ip_limit_{kind}", 2)


class TestIds:
    @pytest.mark.parametrize("suffix", [":replies", ":acts", "%20", "한"])
    def test_only_plain_ids(self, client, auth, new_user, sync_redis, suffix):
        star = _star(client, auth)
        _reply(client, auth, star)
        before = {k: sync_redis.hgetall(k) for k in sync_redis.keys("post:*")}
        other = new_user()
        base = f"/api/v1/posts/{star}{suffix}"
        assert client.get(base, headers=other).status_code == 404
        for action in ("recommend", "report", "block"):
            assert client.post(f"{base}/{action}", headers=other).status_code == 404
        assert {k: sync_redis.hgetall(k) for k in sync_redis.keys("post:*")} == before
        assert client.get(f"/api/v1/posts/{star}/replies").json()["total"] == 1
        assert client.get("/api/v1/me/stars", headers=auth).status_code == 200
        assert client.get("/api/v1/posts/ranking/recs").status_code == 200

    def test_stray_fields_do_not_break_stories(self, client, auth, sync_redis):
        star = _star(client, auth)
        _reply(client, auth, star)
        sync_redis.hset(f"post:{star}:replies", mapping={"score": "5", "status": "blinded"})
        assert client.get(f"/api/v1/posts/{star}/replies").json()["total"] == 1

    @pytest.mark.parametrize("path", ["/api/v1/posts/", "/api/v1/posts/permanent"])
    def test_huge_page_is_422(self, client, path):
        assert client.get(path, params={"page": 10**30}).status_code == 422

    @pytest.mark.parametrize("token", ["v1.anon_x.é", "adm1.1.a.b.é"])
    def test_odd_token_is_401(self, client, token):
        path = "/api/v1/admin/session" if token.startswith("adm1") else "/api/v1/blocks"
        r = client.get(path, headers={"Authorization": f"Bearer {token}".encode("latin-1")})
        assert r.status_code == 401


class TestBody:
    def test_large_body_is_413(self, client):
        r = client.post("/api/v1/posts/", content=b"a" * (settings.max_request_body_bytes + 1))
        assert r.status_code == 413
        assert r.headers["x-content-type-options"] == "nosniff"

    async def test_unsized_body_stops_at_limit(self):
        reads = 0
        sent = []

        async def app(scope, receive, send):
            raise AssertionError("앱까지 오면 안 됩니다")

        async def receive():
            nonlocal reads
            reads += 1
            return {"type": "http.request", "body": b"a" * 40, "more_body": True}

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "method": "POST", "headers": []}
        await BodyLimitMiddleware(app, 100)(scope, receive, send)
        assert reads == 3
        assert sent[0]["status"] == 413

    def test_422_does_not_echo_input(self, client):
        secret = "s" * 201
        r = client.post("/api/v1/admin/session", json={"password": secret})
        assert r.status_code == 422
        assert secret not in r.text

    def test_broken_unicode_is_422(self, client, auth):
        r = client.post(
            "/api/v1/posts/",
            content=b'{"content":"\\ud800"}',
            headers={**auth, "Content-Type": "application/json"},
        )
        assert r.status_code == 422


class TestNetworkLimits:
    async def test_take_never_passes_limit_at_once(self, redis_client, monkeypatch):
        monkeypatch.setattr(settings, "reaction_ip_limit_recommend", 3)
        got = await asyncio.gather(
            *(ip_quota.take(redis_client, "recommend", "post_x", "ip") for _ in range(20))
        )
        assert sum(got) == 3
        await ip_quota.give_back(redis_client, "recommend", "post_x", "ip")
        assert await ip_quota.take(redis_client, "recommend", "post_x", "ip")
        assert not await ip_quota.take(redis_client, "recommend", "post_x", "ip")

    def test_story_points_capped_but_stories_allowed(self, client, auth, new_user, ip_limits):
        star = _star(client, auth)
        for _ in range(5):
            _reply(client, _from("1.1.1.1", new_user()), star)
        got = client.get(f"/api/v1/posts/{star}").json()
        assert got["planets"] == 5
        assert got["score"] == 2 * settings.star_reply_points
        _reply(client, _from("2.2.2.2", new_user()), star)
        assert client.get(f"/api/v1/posts/{star}").json()["score"] == 3 * settings.star_reply_points

    def test_second_story_does_not_use_quota(self, client, auth, new_user, ip_limits):
        star = _star(client, auth)
        me = _from("1.1.1.1", new_user())
        for _ in range(3):
            _reply(client, me, star)
        _reply(client, _from("1.1.1.1", new_user()), star)
        assert client.get(f"/api/v1/posts/{star}").json()["score"] == 2 * settings.star_reply_points

    @pytest.mark.parametrize(
        "action, field, message",
        [
            ("recommend", "recommendations", NETWORK_REPLY_RECOMMEND),
            ("report", "reports", NETWORK_REPLY_REPORT),
        ],
    )
    @pytest.mark.parametrize("permanent", [False, True])
    def test_story_reactions_capped(
        self, client, auth, new_user, ip_limits, sync_redis, action, field, message, permanent
    ):
        star = _star(client, auth)
        if permanent:
            sync_redis.hset(f"post:{star}", "score", settings.star_permanent_score - 1)
            client.get(f"/api/v1/posts/{star}", headers=new_user())
        reply = _reply(client, auth, star)
        url = f"/api/v1/posts/{star}/replies/{reply}/{action}"
        me = _from("1.1.1.1", new_user())
        assert client.post(url, headers=me).json()["success"] is True
        assert client.post(url, headers=me).json()["duplicate"] is True
        assert client.post(url, headers=_from("1.1.1.1", new_user())).json()["success"] is True
        over = client.post(url, headers=_from("1.1.1.1", new_user())).json()
        assert (over["success"], over[field], over["message"]) == (False, 2, message)
        assert client.post(url, headers=_from("2.2.2.2", new_user())).json()[field] == 3

    def test_likes_on_many_stories_share_star_cap(self, client, auth, new_user, ip_limits):
        star = _star(client, auth)
        replies = [_reply(client, auth, star) for _ in range(4)]
        before = client.get(f"/api/v1/posts/{star}").json()["score"]
        for reply in replies:
            r = client.post(
                f"/api/v1/posts/{star}/replies/{reply}/recommend",
                headers=_from("1.1.1.1", new_user()),
            )
            assert r.json()["success"] is True
        after = client.get(f"/api/v1/posts/{star}").json()["score"]
        assert after - before == 2 * settings.star_reply_like_points

    def test_missing_story_is_404(self, client, auth, ip_limits):
        star = _star(client, auth)
        for _ in range(4):
            r = client.post(f"/api/v1/posts/{star}/replies/reply_x/report", headers=auth)
            assert r.status_code == 404

    def test_suggestions_rate_limited(self, client, auth, monkeypatch):
        monkeypatch.setattr(settings, "rate_limit_suggest_ip_per_minute", 1)
        star = _star(client, auth)
        url = f"/api/v1/posts/{star}/links/suggestions"
        assert client.get(url).status_code == 200
        assert client.get(url).status_code == 429


class TestKeeper:
    def test_own_story_like_not_counted(self, client, auth, new_user):
        star = _star(client, auth)
        writer = new_user()
        reply = _reply(client, writer, star)
        url = f"/api/v1/posts/{star}/replies/{reply}/recommend"
        r = client.post(url, headers=writer).json()
        assert (r["success"], r["recommendations"], r["message"]) == (False, 0, OWN_REPLY)
        links = f"/api/v1/posts/{star}/links"
        assert client.get(links, headers=writer).json()["is_keeper"] is False
        assert client.post(url, headers=new_user()).json()["success"] is True
        assert client.get(links, headers=writer).json()["is_keeper"] is True

    def test_link_target_must_be_plain_id(self, client, auth):
        star = _star(client, auth)
        r = client.post(
            f"/api/v1/posts/{star}/links", json={"target_id": "a|b"}, headers=auth
        )
        assert r.status_code == 404


class TestAddresses:
    def test_ipv6_grouped_by_64(self):
        assert hash_ip("2001:db8:1:2::1") == hash_ip("2001:db8:1:2:ffff::9")
        assert hash_ip("2001:db8:1:2::1") != hash_ip("2001:db8:1:3::1")
        assert hash_ip("::ffff:1.2.3.4") == hash_ip("1.2.3.4")
        assert hash_ip("1.2.3.4") != hash_ip("1.2.3.5")
        assert hash_ip("unknown") == hash_ip("unknown")

    def test_proxy_address_wins(self, monkeypatch):
        from starlette.requests import Request

        monkeypatch.setattr(settings, "trust_forwarded_for", True)
        scope = {
            "type": "http",
            "client": ("10.0.0.1", 1),
            "headers": [(b"x-forwarded-for", b"9.9.9.9, 1.2.3.4")],
        }
        assert client_ip_hash(Request(scope)) == hash_ip("1.2.3.4")


class TestStreamSlots:
    def test_slots_per_owner(self):
        hub = EventHub(max_clients=10, max_clients_per_owner=2)
        first = hub.subscribe("a")
        hub.subscribe("a")
        with pytest.raises(HubFull):
            hub.subscribe("a")
        hub.subscribe("b")
        hub.unsubscribe(first)
        hub.unsubscribe(first)  # 두 번 풀어도 한 자리만 납니다
        hub.subscribe("a")
        with pytest.raises(HubFull):
            hub.subscribe("a")

    async def test_slot_freed_when_closed_before_start(self):
        from app.api.endpoints.stream import _StarStream
        from app.services.events import sse_stream

        hub = EventHub(max_clients=1)
        sub = hub.subscribe("a")

        async def gone():
            return True

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            raise OSError("연결 끊김")

        response = _StarStream(lambda: hub.unsubscribe(sub), sse_stream(sub, hub, 1, gone))
        with pytest.raises(BaseException):
            await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        assert hub.client_count == 0


@pytest.mark.parametrize(
    "text", ["０１０-１２３４-５６７８", "010-12\u200b34-5678", "a\u200b@example.com"]
)
def test_personal_info_variants(text):
    assert find_personal_info(text)


def test_awarded_flag_defaults():
    assert ss.ReplyCreated(ss.NOT_FOUND).awarded is False
