"""
쓰기 멈춤 테스트

- 운영자가 별이나 이야기에서 글쓴이의 쓰기를 멈추면 새 별·이야기를 쓸 수 없음
- 올라온 글, 다른 사람, 공감·읽기에는 영향 없음
- 관리자 응답에 익명 ID가 실리지 않음, 풀기와 기한, 가입한 사람의 다른 기기, 탈퇴
"""

import time

import pytest

from app.core.anon import verify_token
from app.services.lifecycle import migrate_promoted
from app.services.redis_service import RedisService
from tests.test_account import A, bearer, code_login, signup

ADMIN = "/api/v1/admin"


def _post(client, headers, content="별 하나"):
    return client.post("/api/v1/posts/", json={"content": content}, headers=headers)


def _reply(client, headers, star, content="이야기 하나"):
    return client.post(f"/api/v1/posts/{star}/replies", json={"content": content}, headers=headers)


def _pause(client, admin, star, **body):
    return client.post(f"{ADMIN}/stars/{star}/pause-author", json=body, headers=admin)


def _anon(headers):
    return verify_token(headers["Authorization"].removeprefix("Bearer "))


def test_paused_author_cannot_write(client, admin, new_user):
    troll, other = new_user(), new_user()
    first, second = (_post(client, troll, t).json()["id"] for t in ("하나", "둘"))
    others = _post(client, other).json()["id"]
    r = _pause(client, admin, first, days=1, note=" 괴롭힘 ")
    assert r.status_code == 201, r.text
    assert r.json()["note"] == "괴롭힘"
    assert _anon(troll) not in r.text

    for refused in (_post(client, troll), _reply(client, troll, others)):
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "WRITING_PAUSED"
    # 올라온 글과 다른 사람은 그대로
    listed = [p["id"] for p in client.get("/api/v1/posts/").json()["posts"]]
    assert {first, second, others} <= set(listed)
    assert _post(client, other).status_code == 201
    assert client.post(f"/api/v1/posts/{others}/recommend", headers=troll).status_code == 200


def test_pause_from_story(client, admin, new_user):
    keeper, troll = new_user(), new_user()
    star = _post(client, keeper).json()["id"]
    story = _reply(client, troll, star).json()["reply"]["id"]
    url = f"{ADMIN}/stars/{star}/replies"
    assert client.post(f"{url}/{story}/pause-author", json={}, headers=admin).status_code == 201
    assert client.post(f"{url}/reply_no/pause-author", json={}, headers=admin).status_code == 404
    assert _post(client, troll).status_code == 403
    assert _post(client, keeper).status_code == 201


def test_list_lift_and_overlap(client, admin, new_user):
    troll = new_user()
    star = _post(client, troll).json()["id"]
    long, short = (_pause(client, admin, star, days=d).json()["id"] for d in (7, 1))
    body = client.get(f"{ADMIN}/pauses", headers=admin)
    assert [p["id"] for p in body.json()] == [short, long]
    assert _anon(troll) not in body.text
    assert client.delete(f"{ADMIN}/pauses/{long}", headers=admin).status_code == 204
    assert _post(client, troll).status_code == 403  # 짧은 멈춤이 남아 있음
    assert client.delete(f"{ADMIN}/pauses/{short}", headers=admin).status_code == 204
    assert client.delete(f"{ADMIN}/pauses/{short}", headers=admin).status_code == 404
    assert _post(client, troll).status_code == 201
    assert client.get(f"{ADMIN}/pauses", headers=admin).json() == []


def test_ends_by_itself(client, admin, new_user, sync_redis):
    troll = new_user()
    star = _post(client, troll).json()["id"]
    pause = _pause(client, admin, star, days=7).json()["id"]
    of_key = f"pauses:of:{_anon(troll)}"
    week = 7 * 86400
    assert week - 60 < sync_redis.ttl(f"pause:{pause}") <= week
    assert week - 60 < sync_redis.ttl(of_key) <= week + 1
    past = time.time() - 1
    sync_redis.zadd(of_key, {pause: past})
    sync_redis.zadd("pauses:all", {pause: past})
    assert _post(client, troll).status_code == 201
    assert client.get(f"{ADMIN}/pauses", headers=admin).json() == []


async def test_permanent_star(client, admin, new_user, redis_client, star_store):
    troll = new_user()
    star = _post(client, troll).json()["id"]
    for _ in range(20):
        client.post(f"/api/v1/posts/{star}/recommend", headers=new_user())
    await migrate_promoted(RedisService(redis_client), star_store, [star])
    assert _pause(client, admin, star).status_code == 201
    assert _post(client, troll).status_code == 403


def test_follows_account_and_leaving_erases(client, admin, new_user, sync_redis):
    phone, laptop = new_user(), new_user()
    star = _post(client, laptop).json()["id"]
    assert _pause(client, admin, star).status_code == 201
    session, code, _ = signup(client, phone)
    assert _post(client, session).status_code == 201
    second = bearer(code_login(client, code, laptop).json()["token"])
    for headers in (session, second):  # 이어지면 어느 기기에서도 쓸 수 없음
        assert _post(client, headers).status_code == 403
    res = client.request("DELETE", A, params={"stars": "keep"}, headers=session)
    assert res.status_code in (200, 204), res.text
    assert not sync_redis.keys("pause:*") and not sync_redis.keys("pauses:of:*")
    # 작성자 기록이 지워진 글
    assert _pause(client, admin, star).status_code == 409


def test_unknown_star_and_bad_days(client, admin, auth):
    assert _pause(client, admin, "post_nope").status_code == 404
    star = _post(client, auth).json()["id"]
    assert _pause(client, admin, star, days=3650).status_code == 422


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "stars/post_x/pause-author"),
        ("POST", "stars/post_x/replies/reply_x/pause-author"),
        ("GET", "pauses"),
        ("DELETE", "pauses/pause_x"),
    ],
)
def test_needs_admin(client, auth, method, path):
    kwargs = {"json": {}} if method == "POST" else {}
    assert client.request(method, f"{ADMIN}/{path}", **kwargs).status_code == 401
    assert client.request(method, f"{ADMIN}/{path}", headers=auth, **kwargs).status_code == 401
