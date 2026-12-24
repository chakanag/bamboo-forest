"""
패스키(WebAuthn) 등록과 확인

브라우저·앱이 패스키를 만들거나 쓰기 전에 서버가 한 번만 쓰는 챌린지를 내주고, 돌아온 서명을
확인합니다. 챌린지는 Redis에 PASSKEY_CHALLENGE_TTL초만 두고, 꺼내는 즉시 지웁니다.

- 챌린지에는 용도(kind)와 주인(subject: 가입하는 익명 ID나 계정 ID)을 함께 적어, 다른 용도나
  다른 사람의 요청에 돌려쓸 수 없게 합니다.
- 화면 잠금(지문·얼굴·PIN) 확인을 거친 서명만 받습니다. 패스키 하나로 로그인하기 때문입니다.
- 기기 제조사 증명(attestation)은 받지 않습니다. 어떤 기기인지 알 필요가 없습니다.
"""

import json
import secrets
from datetime import datetime, timezone
from typing import Literal, Optional

import redis.asyncio as redis
from loguru import logger
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.core.config import get_settings
from app.services.account_store import NewPasskey, SqliteAccountStore

Kind = Literal["signup", "add", "login", "reauth"]
RP_NAME = "SalStar"


class PasskeyRejected(Exception):
    """챌린지가 만료됐거나 서명이 맞지 않습니다."""


def _key(ceremony_id: str) -> str:
    return f"passkey:{ceremony_id}"


async def _remember(
    redis_client: redis.Redis, kind: Kind, subject: str, challenge: bytes, handle: bytes = b""
) -> str:
    ceremony_id = secrets.token_urlsafe(18)
    state = {
        "kind": kind,
        "subject": subject,
        "challenge": bytes_to_base64url(challenge),
        "handle": bytes_to_base64url(handle),
    }
    await redis_client.set(
        _key(ceremony_id), json.dumps(state), ex=get_settings().passkey_challenge_ttl
    )
    return ceremony_id


async def _take(redis_client: redis.Redis, ceremony_id: str, kind: Kind, subject: str) -> dict:
    """챌린지를 꺼내면서 지웁니다 (한 번만 쓰기)."""
    raw = await redis_client.getdel(_key(ceremony_id))
    if not raw:
        raise PasskeyRejected("챌린지 없음")
    state = json.loads(raw)
    if state["kind"] != kind or state["subject"] != subject:
        raise PasskeyRejected("챌린지 용도가 다름")
    return state


async def registration_options(
    redis_client: redis.Redis,
    kind: Literal["signup", "add"],
    subject: str,
    user_handle: Optional[bytes] = None,
    existing: Optional[list[str]] = None,
) -> tuple[str, dict]:
    """새 패스키를 만들 때 브라우저에 줄 설정. (ceremony_id, publicKey 설정)"""
    handle = user_handle or secrets.token_bytes(32)
    # 이름은 암호 관리자에서 계정을 구분하는 데만 쓰입니다. 개인정보나 익명 ID는 넣지 않습니다.
    name = f"SalStar {datetime.now(timezone.utc).date().isoformat()}"
    options = generate_registration_options(
        rp_id=get_settings().passkey_rp_id,
        rp_name=RP_NAME,
        user_id=handle,
        user_name=name,
        user_display_name=name,
        timeout=get_settings().passkey_challenge_ttl * 1000,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in existing or []
        ],
    )
    ceremony_id = await _remember(redis_client, kind, subject, options.challenge, handle)
    return ceremony_id, json.loads(options_to_json(options))


async def verify_registration(
    redis_client: redis.Redis,
    kind: Literal["signup", "add"],
    subject: str,
    ceremony_id: str,
    credential: dict,
) -> tuple[NewPasskey, bytes]:
    """새 패스키 응답을 확인합니다. (패스키, user_handle)"""
    state = await _take(redis_client, ceremony_id, kind, subject)
    settings = get_settings()
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(state["challenge"]),
            expected_rp_id=settings.passkey_rp_id,
            expected_origin=settings.passkey_origin_list,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        logger.info(f"패스키 등록 거절: {type(exc).__name__}: {exc}")
        raise PasskeyRejected("등록 확인 실패") from exc
    passkey = NewPasskey(
        credential_id=bytes_to_base64url(verified.credential_id),
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        synced=verified.credential_backed_up,
    )
    return passkey, base64url_to_bytes(state["handle"])


async def authentication_options(
    redis_client: redis.Redis,
    kind: Literal["login", "reauth"],
    subject: str = "",
    allowed: Optional[list[str]] = None,
) -> tuple[str, dict]:
    """패스키로 확인할 때 브라우저에 줄 설정. 로그인은 계정을 모르므로 allowed 없이 부릅니다."""
    options = generate_authentication_options(
        rp_id=get_settings().passkey_rp_id,
        timeout=get_settings().passkey_challenge_ttl * 1000,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in allowed or []
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    ceremony_id = await _remember(redis_client, kind, subject, options.challenge)
    return ceremony_id, json.loads(options_to_json(options))


async def verify_authentication(
    redis_client: redis.Redis,
    store: SqliteAccountStore,
    kind: Literal["login", "reauth"],
    ceremony_id: str,
    credential: dict,
    subject: str = "",
) -> str:
    """패스키 서명을 확인하고 그 패스키의 계정 ID를 돌려줍니다."""
    state = await _take(redis_client, ceremony_id, kind, subject)
    settings = get_settings()
    credential_id = credential.get("id")
    record = await store.find_passkey(credential_id) if isinstance(credential_id, str) else None
    if record is None:
        raise PasskeyRejected("모르는 패스키")
    if kind == "reauth" and record["account_id"] != subject:
        raise PasskeyRejected("다른 계정의 패스키")
    try:
        handle = credential["response"].get("userHandle")
        if handle and base64url_to_bytes(handle) != record["user_handle"]:
            raise PasskeyRejected("계정 식별값이 다름")
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(state["challenge"]),
            expected_rp_id=settings.passkey_rp_id,
            expected_origin=settings.passkey_origin_list,
            credential_public_key=record["public_key"],
            credential_current_sign_count=record["sign_count"],
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.info(f"패스키 확인 거절: {type(exc).__name__}: {exc}")
        raise PasskeyRejected("서명 확인 실패") from exc
    await store.touch_passkey(
        record["id"], verified.new_sign_count, verified.credential_backed_up
    )
    return record["account_id"]
