"""
선택 가입(패스키 + 복구 코드) 테스트

- 가입하지 않아도 모두 그대로 되고, 공개 응답에 가입 여부가 드러나지 않습니다.
- 가입하면 이 기기의 별이 계정에 이어지고, 다른 기기에서 로그인해도 같은 사람으로 이어집니다.
- 남의 익명 ID나 계정을 가져갈 수 없습니다.
- 탈퇴하면 고른 대로 별을 지우거나, 남기되 작성자 기록을 지웁니다.
"""

import asyncio
import json
from datetime import timedelta

import fakeredis
import pytest

from app.core.account_tokens import new_recovery_code, normalize_recovery_code
from app.core.anon import issue_token, verify_token
from app.core.config import Settings, get_settings
from app.services import account_erase, account_store as account_store_module
from tests.passkey_device import PasskeyDevice

A = "/api/v1/account"


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def anon_of(headers: dict) -> str:
    return verify_token(headers["Authorization"].removeprefix("Bearer "))


def write_star(client, headers, content="내 별") -> str:
    res = client.post("/api/v1/posts/", json={"content": content}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def write_story(client, headers, star_id, content="이야기") -> str:
    res = client.post(
        f"/api/v1/posts/{star_id}/replies", json={"content": content}, headers=headers
    )
    assert res.status_code == 201, res.text
    return res.json()["reply"]["id"]


def make_permanent(client, new_user, star_id):
    for _ in range(20):
        res = client.post(f"/api/v1/posts/{star_id}/recommend", headers=new_user())
        assert res.status_code == 200
    assert client.get(f"/api/v1/posts/{star_id}").json()["status"] == "permanent"


def signup(client, headers, device=None):
    """패스키로 가입하고 (세션 헤더, 복구 코드, 기기)를 돌려줍니다."""
    device = device or PasskeyDevice()
    options = client.post(f"{A}/passkey/signup/options", headers=headers)
    assert options.status_code == 200, options.text
    body = options.json()
    res = client.post(
        f"{A}/passkey/signup",
        headers=headers,
        json={"ceremony_id": body["ceremony_id"], "credential": device.create(body["public_key"])},
    )
    assert res.status_code == 201, res.text
    return bearer(res.json()["token"]), res.json()["recovery_code"], device


def passkey_login(client, device, headers=None, **extra):
    body = client.post(f"{A}/passkey/login/options").json()
    return client.post(
        f"{A}/passkey/login",
        headers=headers or {},
        json={
            "ceremony_id": body["ceremony_id"],
            "credential": device.get(body["public_key"]),
            **extra,
        },
    )


def code_login(client, code, headers=None, **extra):
    return client.post(
        f"{A}/code/login", headers=headers or {}, json={"recovery_code": code, **extra}
    )


def age_verification(account_store):
    """본인 확인을 한 지 오래된 것처럼 만듭니다."""
    account_store._conn.execute(
        "UPDATE account_sessions SET verified_at = '2020-01-01T00:00:00+00:00'"
    )


class TestSignup:
    def test_passkey_signup_keeps_my_stars(self, client, auth):
        star_id = write_star(client, auth)
        session, code, _ = signup(client, auth)
        mine = client.get("/api/v1/me/stars", headers=session).json()
        assert [s["id"] for s in mine["stars"]] == [star_id]
        assert mine["has_account"] is True
        assert normalize_recovery_code(code)

    def test_no_personal_data_is_asked_or_stored(self, client, auth, account_store):
        device = PasskeyDevice()
        options = client.post(f"{A}/passkey/signup/options", headers=auth).json()["public_key"]
        assert options["user"]["name"].startswith("SalStar ")
        assert anon_of(auth) not in json.dumps(options)
        assert options["attestation"] == "none"
        _, code, _ = signup(client, auth, device)
        dump = "\n".join(account_store._conn.iterdump())
        assert code not in dump and normalize_recovery_code(code) not in dump

    def test_session_token_is_stored_only_as_hash(self, client, auth, account_store):
        session, _, _ = signup(client, auth)
        token = session["Authorization"].removeprefix("Bearer ")
        assert token not in "\n".join(account_store._conn.iterdump())

    def test_signup_needs_anonymous_token(self, client):
        assert client.post(f"{A}/passkey/signup/options").status_code == 401
        assert client.post(f"{A}/code/signup/start").status_code == 401

    def test_signup_while_signed_in_is_refused(self, client, auth):
        session, _, _ = signup(client, auth)
        assert client.post(f"{A}/passkey/signup/options", headers=session).status_code == 409

    def test_code_only_signup(self, client, auth):
        star_id = write_star(client, auth)
        code = client.post(f"{A}/code/signup/start", headers=auth).json()["recovery_code"]
        # 저장했다고 답하기 전에는 아무것도 바뀌지 않습니다.
        assert client.get("/api/v1/me/stars", headers=auth).json()["has_account"] is False
        res = client.post(f"{A}/code/signup", headers=auth, json={"recovery_code": code})
        assert res.status_code == 201
        mine = client.get("/api/v1/me/stars", headers=bearer(res.json()["token"])).json()
        assert [s["id"] for s in mine["stars"]] == [star_id]
        assert code_login(client, code.lower().replace("-", " ")).status_code == 200

    def test_code_signup_rejects_code_of_someone_else(self, client, new_user):
        me, other = new_user(), new_user()
        client.post(f"{A}/code/signup/start", headers=me)
        code = client.post(f"{A}/code/signup/start", headers=other).json()["recovery_code"]
        res = client.post(f"{A}/code/signup", headers=me, json={"recovery_code": code})
        assert res.status_code == 400
        res = client.post(f"{A}/code/signup", headers=me, json={"recovery_code": "틀린 코드"})
        assert res.status_code == 400


class TestOpeningDay:
    def test_signup_opens_on_the_day(self, client, new_user, monkeypatch):
        _, code, _ = signup(client, new_user())
        monkeypatch.setattr(get_settings(), "accounts_open_on", "2999-01-01")
        me = new_user()
        for url in ("passkey/signup/options", "code/signup/start"):
            res = client.post(f"{A}/{url}", headers=me)
            assert res.status_code == 403 and res.json()["detail"]["code"] == "SIGNUP_CLOSED"
        info = client.get("/api/v1/auth/beta").json()
        assert info["signup_open"] is False and info["signup_opens_on"] == "2999-01-01"
        assert code_login(client, code).status_code == 200  # 이미 가입한 사람은 그대로 로그인
        monkeypatch.setattr(get_settings(), "accounts_open_on", "2026-01-01")
        info = client.get("/api/v1/auth/beta").json()
        assert info["signup_open"] is True and info["signup_opens_on"] is None
        signup(client, me)

    def test_bad_day_is_noticed_at_start(self):
        with pytest.raises(ValueError):
            Settings(accounts_open_on="1월 1일")


class TestAnonymousStaysTheSame:
    def test_everything_works_without_account(self, client, new_user):
        me, other = new_user(), new_user()
        star_id = write_star(client, me)
        write_story(client, other, star_id)
        assert client.post(f"/api/v1/posts/{star_id}/recommend", headers=other).json()["success"]
        mine = client.get("/api/v1/me/stars", headers=me).json()
        assert [s["id"] for s in mine["stars"]] == [star_id] and mine["has_account"] is False
        stories = client.get("/api/v1/me/stars", headers=other).json()["stories"]
        assert stories[0]["star"]["id"] == star_id

    def test_public_responses_do_not_show_membership(self, client, new_user):
        member_before, plain = new_user(), new_user()
        session, _, _ = signup(client, member_before)
        ids = [write_star(client, session, "가"), write_star(client, plain, "가")]
        stories = [write_story(client, session, ids[1], "나"), write_story(client, plain, ids[0], "나")]
        a, b = (client.get(f"/api/v1/posts/{i}").json() for i in ids)
        assert set(a) == set(b)
        raw = client.get("/api/v1/posts/").text + "".join(
            client.get(f"/api/v1/posts/{i}/replies").text for i in ids
        )
        assert stories[0] in raw
        for secret in ("acct_", "author", "anon_", "acc1"):
            assert secret not in raw

    def test_my_stars_shows_only_mine(self, client, new_user):
        me, other = new_user(), new_user()
        mine, theirs = write_star(client, me), write_star(client, other)
        write_story(client, other, mine)
        got = client.get("/api/v1/me/stars", headers=me)
        assert [s["id"] for s in got.json()["stars"]] == [mine]
        assert got.json()["stories"] == [] and theirs not in got.text
        assert got.headers["cache-control"] == "no-store"
        assert client.get("/api/v1/me/stars").status_code == 401


class TestSecondDevice:
    def test_same_person_on_second_device(self, client, auth):
        star_id = write_star(client, auth)
        first, _, device = signup(client, auth)
        res = passkey_login(client, device)
        assert res.status_code == 200, res.text
        second = bearer(res.json()["token"])
        assert res.json()["linked_device"] is False
        assert [
            s["id"] for s in client.get("/api/v1/me/stars", headers=second).json()["stars"]
        ] == [star_id]
        # 두 기기가 같은 사람이라 한 별에 한 번만 공감합니다.
        other_star = write_star(client, first)
        assert client.post(f"/api/v1/posts/{other_star}/recommend", headers=first).json()["success"]
        again = client.post(f"/api/v1/posts/{other_star}/recommend", headers=second).json()
        assert again["already_recommended"] is True

    def test_login_links_stars_written_on_this_device(self, client, new_user):
        phone, laptop = new_user(), new_user()
        on_phone, on_laptop = write_star(client, phone), write_star(client, laptop)
        _, code, _ = signup(client, phone)
        res = code_login(client, code, laptop)
        assert res.json()["linked_device"] is True
        mine = client.get("/api/v1/me/stars", headers=bearer(res.json()["token"])).json()
        assert {s["id"] for s in mine["stars"]} == {on_phone, on_laptop}

    def test_login_without_linking_leaves_this_device_alone(self, client, new_user):
        phone, laptop = new_user(), new_user()
        on_laptop = write_star(client, laptop)
        _, code, _ = signup(client, phone)
        res = code_login(client, code, laptop, link_device=False)
        mine = client.get("/api/v1/me/stars", headers=bearer(res.json()["token"])).json()
        assert mine["stars"] == []
        still = client.get("/api/v1/me/stars", headers=laptop).json()
        assert [s["id"] for s in still["stars"]] == [on_laptop]

    def test_linked_device_star_keeps_its_keeper(self, client, new_user):
        phone, laptop = new_user(), new_user()
        star_id = write_star(client, laptop)
        for _ in range(3):
            write_story(client, new_user(), star_id)
        _, code, _ = signup(client, phone)
        session = bearer(code_login(client, code, laptop).json()["token"])
        links = client.get(f"/api/v1/posts/{star_id}/links", headers=session).json()
        assert links["is_keeper"] is True


class TestTakeover:
    def test_linked_anonymous_token_stops_working(self, client, auth):
        """가입 전 토큰 사본으로는 더 이상 그 사람 행세를 할 수 없습니다."""
        write_star(client, auth)
        signup(client, auth)
        assert client.get("/api/v1/me/stars", headers=auth).status_code == 401
        res = client.post("/api/v1/posts/", json={"content": "사칭"}, headers=auth)
        assert res.status_code == 401

    def test_linked_identity_cannot_move_to_another_account(self, client, new_user):
        victim, attacker = new_user(), new_user()
        star_id = write_star(client, victim)
        victim_session, _, _ = signup(client, victim)
        _, code, _ = signup(client, attacker)
        # 훔친 옛 익명 토큰으로 자기 계정에 이으려고 해도 이어지지 않습니다.
        res = code_login(client, code, victim)
        assert res.json()["linked_device"] is False
        stolen = client.get("/api/v1/me/stars", headers=bearer(res.json()["token"])).json()
        assert stolen["stars"] == []
        assert client.post(f"{A}/passkey/signup/options", headers=victim).status_code == 401
        mine = client.get("/api/v1/me/stars", headers=victim_session).json()
        assert [s["id"] for s in mine["stars"]] == [star_id]

    def test_forged_tokens_are_refused(self, client, auth):
        session, _, _ = signup(client, auth)
        anon_id, token = issue_token()
        forged = token.replace(anon_id, anon_of(auth))
        for bad in (forged, "acc1.guess", "acc1.", session["Authorization"][7:] + "x"):
            assert client.get("/api/v1/me/stars", headers=bearer(bad)).status_code == 401

    @pytest.mark.parametrize(
        "device",
        [PasskeyDevice(origin="https://salstar.evil"), PasskeyDevice(verified=False)],
        ids=["다른 사이트", "화면 잠금 확인 안 함"],
    )
    def test_bad_passkey_signup_is_refused(self, client, auth, device):
        body = client.post(f"{A}/passkey/signup/options", headers=auth).json()
        res = client.post(
            f"{A}/passkey/signup",
            headers=auth,
            json={
                "ceremony_id": body["ceremony_id"],
                "credential": device.create(body["public_key"]),
            },
        )
        assert res.status_code == 400 and res.json()["detail"]["code"] == "PASSKEY_FAILED"
        assert client.get("/api/v1/me/stars", headers=auth).json()["has_account"] is False

    def test_bad_passkey_logins_are_refused(self, client, auth):
        _, _, device = signup(client, auth)
        device.origin = "https://salstar.evil"
        assert passkey_login(client, device).status_code == 400
        device.origin, device.verified = "https://salstar.test", False
        assert passkey_login(client, device).status_code == 400
        device.verified = True
        # 서명이 바뀐 응답
        body = client.post(f"{A}/passkey/login/options").json()
        credential = device.get(body["public_key"])
        credential["response"]["signature"] = credential["response"]["signature"][:-8] + "AAAAAAAA"
        payload = {"ceremony_id": body["ceremony_id"], "credential": credential}
        assert client.post(f"{A}/passkey/login", json=payload).status_code == 400
        # 엉뚱한 모양
        for junk in ({}, {"id": 3}, {"id": credential["id"]}, {"id": credential["id"], "response": 1}):
            body = client.post(f"{A}/passkey/login/options").json()
            payload = {"ceremony_id": body["ceremony_id"], "credential": junk}
            assert client.post(f"{A}/passkey/login", json=payload).status_code == 400
        assert passkey_login(client, device).status_code == 200

    def test_challenge_works_once_and_only_for_its_purpose(self, client, new_user):
        me, other = new_user(), new_user()
        session, _, device = signup(client, me)
        body = client.post(f"{A}/passkey/login/options").json()
        payload = {
            "ceremony_id": body["ceremony_id"],
            "credential": device.get(body["public_key"]),
        }
        # 로그인용 챌린지를 본인 확인에 쓸 수 없고, 한 번 꺼낸 챌린지는 사라집니다.
        assert client.post(f"{A}/reauth/passkey", json=payload, headers=session).status_code == 400
        assert client.post(f"{A}/passkey/login", json=payload).status_code == 400
        # 다른 사람이 시작한 가입을 가로채 마칠 수 없습니다.
        third = new_user()
        body = client.post(f"{A}/passkey/signup/options", headers=other).json()
        payload = {
            "ceremony_id": body["ceremony_id"],
            "credential": PasskeyDevice().create(body["public_key"]),
        }
        assert client.post(f"{A}/passkey/signup", json=payload, headers=third).status_code == 400

    def test_wrong_recovery_codes(self, client, auth):
        signup(client, auth)
        for wrong in ("", "ABCDE", new_recovery_code()):
            assert code_login(client, wrong).status_code in (400, 422)


class TestRateLimits:
    def test_recovery_code_guessing_is_limited(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_recovery_ip_per_hour", 3)
        codes = [code_login(client, new_recovery_code()).status_code for _ in range(4)]
        assert codes == [400, 400, 400, 429]

    def test_passkey_attempts_are_limited(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_login_ip_per_10min", 2)
        codes = [client.post(f"{A}/passkey/login/options").status_code for _ in range(3)]
        assert codes == [200, 200, 429]

    def test_signups_per_network_are_limited(self, client, new_user, monkeypatch):
        monkeypatch.setattr(get_settings(), "rate_limit_signup_ip_per_day", 1)
        signup(client, new_user())
        me = new_user()
        code = client.post(f"{A}/code/signup/start", headers=me).json()["recovery_code"]
        res = client.post(f"{A}/code/signup", headers=me, json={"recovery_code": code})
        assert res.status_code == 429


class TestSessions:
    def test_logout_kills_token_at_once(self, client, auth):
        session, _, device = signup(client, auth)
        other = bearer(passkey_login(client, device).json()["token"])
        assert client.post(f"{A}/logout", headers=session).status_code == 204
        res = client.get(A, headers=session)
        assert res.status_code == 401 and res.json()["detail"]["code"] == "SESSION_EXPIRED"
        assert client.post("/api/v1/posts/", json={"content": "x"}, headers=session).status_code == 401
        assert client.get(A, headers=other).json()["sessions"] == 1

    def test_logout_others(self, client, auth):
        session, _, device = signup(client, auth)
        lost = bearer(passkey_login(client, device).json()["token"])
        assert client.post(f"{A}/logout-others", headers=session).json()["logged_out"] == 1
        assert client.get(A, headers=lost).status_code == 401
        assert client.get(A, headers=session).status_code == 200

    def test_unused_session_expires(self, client, auth, monkeypatch):
        session, _, _ = signup(client, auth)
        real = account_store_module._now
        monkeypatch.setattr(account_store_module, "_now", lambda: real() + timedelta(days=100))
        assert client.get(A, headers=session).status_code == 200  # 쓰면 기한이 다시 늘어납니다
        monkeypatch.setattr(account_store_module, "_now", lambda: real() + timedelta(days=270))
        assert client.get(A, headers=session).status_code == 200
        monkeypatch.setattr(account_store_module, "_now", lambda: real() + timedelta(days=451))
        assert client.get(A, headers=session).status_code == 401

    def test_account_pages_need_login(self, client, auth):
        for headers in ({}, auth):
            res = client.get(A, headers=headers)
            assert res.status_code == 403 and res.json()["detail"]["code"] == "ACCOUNT_REQUIRED"


class TestSensitiveChanges:
    CALLS = [
        ("DELETE", A),
        ("POST", f"{A}/recovery-code"),
        ("POST", f"{A}/passkeys/options"),
        ("DELETE", f"{A}/passkeys/1"),
    ]

    @pytest.mark.parametrize("method,url", CALLS)
    def test_need_recent_check(self, client, auth, account_store, method, url):
        session, _, _ = signup(client, auth)
        age_verification(account_store)
        res = client.request(method, url, headers=session)
        assert res.status_code == 403 and res.json()["detail"]["code"] == "REAUTH_REQUIRED"

    def test_reauth_with_passkey(self, client, auth, account_store):
        session, _, device = signup(client, auth)
        age_verification(account_store)
        body = client.post(f"{A}/reauth/passkey/options", headers=session).json()
        assert [c["id"] for c in body["public_key"]["allowCredentials"]] == list(device.keys)
        payload = {
            "ceremony_id": body["ceremony_id"],
            "credential": device.get(body["public_key"]),
        }
        assert client.post(f"{A}/reauth/passkey", json=payload, headers=session).status_code == 204
        assert client.post(f"{A}/recovery-code", headers=session).status_code == 200

    def test_reauth_with_other_account_is_refused(self, client, new_user, account_store):
        session, _, _ = signup(client, new_user())
        _, other_code, other_device = signup(client, new_user())
        age_verification(account_store)
        body = client.post(f"{A}/reauth/passkey/options", headers=session).json()
        payload = {
            "ceremony_id": body["ceremony_id"],
            "credential": other_device.get(body["public_key"]),
        }
        assert client.post(f"{A}/reauth/passkey", json=payload, headers=session).status_code == 400
        res = client.post(f"{A}/reauth/code", json={"recovery_code": other_code}, headers=session)
        assert res.status_code == 400
        assert client.request("DELETE", A, headers=session).status_code == 403

    def test_new_recovery_code_replaces_old_one(self, client, auth, account_store):
        session, old, _ = signup(client, auth)
        age_verification(account_store)
        res = client.post(f"{A}/reauth/code", json={"recovery_code": old}, headers=session)
        assert res.status_code == 204
        new = client.post(f"{A}/recovery-code", headers=session).json()["recovery_code"]
        assert code_login(client, old).status_code == 400
        assert code_login(client, new).status_code == 200

    def test_add_and_delete_passkey(self, client, new_user):
        session, code, old_device = signup(client, new_user())
        other_session, _, _ = signup(client, new_user())
        body = client.post(f"{A}/passkeys/options", headers=session).json()
        assert [c["id"] for c in body["public_key"]["excludeCredentials"]] == list(old_device.keys)
        tablet = PasskeyDevice(synced=False)
        payload = {
            "ceremony_id": body["ceremony_id"],
            "credential": tablet.create(body["public_key"]),
        }
        assert client.post(f"{A}/passkeys", json=payload, headers=session).status_code == 204
        passkeys = client.get(A, headers=session).json()["passkeys"]
        assert [p["synced"] for p in passkeys] == [True, False]
        # 남의 패스키는 지울 수 없습니다.
        lost = passkeys[0]["id"]
        url = f"{A}/passkeys/{lost}"
        assert client.request("DELETE", url, headers=other_session).status_code == 404
        assert client.request("DELETE", url, headers=session).status_code == 204
        assert passkey_login(client, old_device).status_code == 400
        assert passkey_login(client, tablet).status_code == 200


def run_erasure(fake_server, star_store, account_store):
    """서버 정리 주기의 마지막 지우기를 바로 돌립니다."""

    async def go():
        client = fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)
        return await account_erase.finish_pending(client, star_store, account_store)

    return asyncio.run(go())


def everything(sync_redis, star_store) -> str:
    """Redis와 별 저장소에 남은 모든 값"""
    out = []
    for key in sync_redis.keys("*"):
        if key.startswith(("rl:", "metrics:", "signup-code:")):
            continue  # 속도 제한 숫자(곧 사라짐)와 통계
        kind = sync_redis.type(key)
        if kind == "hash":
            out.append(f"{key} {sync_redis.hgetall(key)}")
        elif kind == "set":
            out.append(f"{key} {sync_redis.smembers(key)}")
    out += star_store._conn.iterdump()
    return "\n".join(out)


class TestDeleteAccount:
    @pytest.fixture
    def scene(self, client, new_user):
        """살아 있는 별·영원한 별·이야기·공감을 남긴 두 기기짜리 계정"""
        phone, laptop, friend = new_user(), new_user(), new_user()
        live = write_star(client, phone, "살아 있는 별")
        forever = write_star(client, laptop, "영원한 별")
        friends_live = write_star(client, friend, "친구 별")
        friends_forever = write_star(client, friend, "친구의 영원한 별")
        stories = [
            write_story(client, phone, friends_live, "폰에서 쓴 이야기"),
            write_story(client, laptop, friends_forever, "노트북에서 쓴 이야기"),
        ]
        write_story(client, friend, live, "친구 이야기")
        client.post(f"/api/v1/posts/{friends_live}/recommend", headers=phone)
        client.post(f"/api/v1/posts/{friends_forever}/recommend", headers=laptop)
        make_permanent(client, new_user, forever)
        make_permanent(client, new_user, friends_forever)
        _, code, _ = signup(client, phone)
        session = bearer(code_login(client, code, laptop).json()["token"])
        return {
            "session": session,
            "code": code,
            "ids": {anon_of(phone), anon_of(laptop)},
            "mine": [live, forever],
            "friends": [friends_live, friends_forever],
            "stories": stories,
        }

    def _mentions(self, scene, sync_redis, star_store) -> list[str]:
        dump = everything(sync_redis, star_store)
        return [i for i in scene["ids"] if i in dump]

    def test_delete_with_stars(self, client, scene, sync_redis, star_store, account_store):
        assert set(self._mentions(scene, sync_redis, star_store)) == scene["ids"]
        likes = [client.get(f"/api/v1/posts/{i}").json()["recommendations"] for i in scene["friends"]]
        assert client.request("DELETE", A, headers=scene["session"]).status_code == 204
        for star_id in scene["mine"]:
            assert client.get(f"/api/v1/posts/{star_id}").status_code == 404
        for star_id in scene["friends"]:
            star = client.get(f"/api/v1/posts/{star_id}").json()
            replies = client.get(f"/api/v1/posts/{star_id}/replies").json()["replies"]
            assert replies == [] and star["planets"] == 0
        after = [client.get(f"/api/v1/posts/{i}").json()["recommendations"] for i in scene["friends"]]
        assert after == likes  # 친구 별이 받은 공감 수는 줄지 않습니다
        assert self._mentions(scene, sync_redis, star_store) == []
        assert client.get(A, headers=scene["session"]).status_code == 401
        assert code_login(client, scene["code"]).status_code == 400

    def test_delete_but_keep_stars(self, client, scene, sync_redis, star_store):
        res = client.request("DELETE", f"{A}?stars=keep", headers=scene["session"])
        assert res.status_code == 204
        for star_id in scene["mine"]:
            assert client.get(f"/api/v1/posts/{star_id}").json()["content"]
        contents = [
            r["content"]
            for i in scene["friends"]
            for r in client.get(f"/api/v1/posts/{i}/replies").json()["replies"]
        ]
        assert contents == ["폰에서 쓴 이야기", "노트북에서 쓴 이야기"]
        assert self._mentions(scene, sync_redis, star_store) == []
        # 남긴 살아 있는 별의 수명은 그대로 흘러갑니다 (TTL 없는 키가 생기지 않음).
        for key in sync_redis.keys("post:*"):
            assert sync_redis.ttl(key) > 0, key

    def test_star_moving_to_storage_is_erased_later(
        self, client, scene, fake_server, sync_redis, star_store, account_store, monkeypatch
    ):
        client.request("DELETE", A, headers=scene["session"])
        author = sorted(scene["ids"])[0]
        late = {
            "id": "post_late", "content_type": "text", "content": "늦게 옮겨진 별", "tags": [],
            "author_id": author, "created_at": "2026-12-24T00:00:00+00:00",
            "promoted_at": "2026-12-24T00:00:00+00:00", "views": 0, "recommendations": 0,
            "reports": 0, "score": 100, "status": "permanent",
        }
        star_store._save_sync(late, [(author, "view")])
        assert run_erasure(fake_server, star_store, account_store) == 0  # 아직 기다리는 중
        real = account_store_module._now
        monkeypatch.setattr(account_store_module, "_now", lambda: real() + timedelta(seconds=60))
        assert run_erasure(fake_server, star_store, account_store) == 2
        assert client.get("/api/v1/posts/post_late").status_code == 404
        assert self._mentions(scene, sync_redis, star_store) == []
        assert run_erasure(fake_server, star_store, account_store) == 0

    def test_failed_erase_is_retried(
        self, client, scene, fake_server, star_store, account_store, monkeypatch
    ):
        async def boom(*args, **kwargs):
            raise RuntimeError("저장소가 잠깐 멈춤")

        with monkeypatch.context() as m:
            m.setattr(account_erase, "erase", boom)
            assert client.request("DELETE", A, headers=scene["session"]).status_code == 204
        assert client.get(f"/api/v1/posts/{scene['mine'][1]}").status_code == 200
        real = account_store_module._now
        monkeypatch.setattr(account_store_module, "_now", lambda: real() + timedelta(seconds=60))
        assert run_erasure(fake_server, star_store, account_store) == 2
        for star_id in scene["mine"]:
            assert client.get(f"/api/v1/posts/{star_id}").status_code == 404

    def test_others_are_untouched(self, client, new_user, scene):
        other = new_user()
        star_id = write_star(client, other)
        other_session, _, _ = signup(client, other)
        client.request("DELETE", A, headers=scene["session"])
        mine = client.get("/api/v1/me/stars", headers=other_session).json()
        assert [s["id"] for s in mine["stars"]] == [star_id]


def test_file_store_survives_restart(tmp_path):
    """운영처럼 파일에 두면 서버를 다시 켜도 계정이 남습니다."""
    path = str(tmp_path / "accounts.db")

    async def first():
        store = account_store_module.SqliteAccountStore(path)
        account_id = await store.create_account("anon_a", "recovery", "session")
        store.close()
        return account_id

    async def second():
        store = account_store_module.SqliteAccountStore(path)
        session = await store.get_session("session")
        claimed = await store.is_claimed("anon_a")
        store.close()
        return session, claimed

    account_id = asyncio.run(first())
    session, claimed = asyncio.run(second())
    assert session.account_id == account_id and claimed


class TestBlocksAndAccounts:
    """차단 목록과 계정이 만나는 곳"""

    @staticmethod
    def block(client, headers, star_id):
        return client.post(f"/api/v1/posts/{star_id}/block", headers=headers)

    @staticmethod
    def count(client, headers):
        return client.get("/api/v1/blocks", headers=headers).json()["blocked_count"]

    def test_signup_keeps_blocks(self, client, new_user):
        me, troll = new_user(), new_user()
        assert self.block(client, me, write_star(client, troll)).status_code == 200
        session, _, _ = signup(client, me)
        assert self.count(client, session) == 1

    def test_login_brings_this_devices_blocks(self, client, new_user, sync_redis):
        phone, laptop, troll, other = new_user(), new_user(), new_user(), new_user()
        troll_star, other_star = write_star(client, troll), write_star(client, other)
        self.block(client, phone, troll_star)
        self.block(client, laptop, other_star)
        session, code, _ = signup(client, phone)
        second = bearer(code_login(client, code, laptop).json()["token"])
        assert self.count(client, session) == self.count(client, second) == 2
        listed = [p["id"] for p in client.get("/api/v1/posts/", headers=second).json()["posts"]]
        assert troll_star not in listed and other_star not in listed
        assert not sync_redis.exists(f"blocks:{anon_of(laptop)}")
        assert sync_redis.ttl(f"blocks:{anon_of(phone)}") > 0

    def test_login_without_linking_leaves_blocks_on_device(self, client, new_user):
        phone, laptop, troll = new_user(), new_user(), new_user()
        self.block(client, laptop, write_star(client, troll))
        session, code, _ = signup(client, phone)
        assert code_login(client, code, laptop, link_device=False).status_code == 200
        assert self.count(client, session) == 0
        assert self.count(client, laptop) == 1

    def test_my_other_device_is_never_blocked(self, client, new_user):
        phone, laptop = new_user(), new_user()
        laptop_star = write_star(client, laptop)
        # 잇기 전에 서로 차단해 두었어도, 이어지면 내 별이 다시 보입니다.
        assert self.block(client, phone, laptop_star).status_code == 200
        session, code, _ = signup(client, phone)
        code_login(client, code, laptop)
        assert self.count(client, session) == 0
        assert self.block(client, session, laptop_star).status_code == 400

    @pytest.mark.parametrize("stars", ["delete", "keep"])
    def test_leaving_clears_blocks_both_ways(self, client, new_user, sync_redis, stars):
        me, troll, hater = new_user(), new_user(), new_user()
        self.block(client, me, write_star(client, troll))
        self.block(client, hater, write_star(client, me))
        self.block(client, hater, write_star(client, troll))
        session, _, _ = signup(client, me)
        res = client.request("DELETE", A, params={"stars": stars}, headers=session)
        assert res.status_code in (200, 204), res.text
        assert not sync_redis.exists(f"blocks:{anon_of(me)}")
        # 남의 목록에서는 내 ID만 빠지고 나머지는 그대로입니다.
        assert sync_redis.smembers(f"blocks:{anon_of(hater)}") == {anon_of(troll)}
