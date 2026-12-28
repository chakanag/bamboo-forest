"""
선택 가입 API (패스키 + 복구 코드)

가입하지 않아도 모든 기능을 그대로 씁니다. 가입하면 다른 기기에서도 내 별이 이어집니다.
이름·이메일·전화번호는 받지 않고, 누가 가입했는지는 어떤 공개 응답에도 나오지 않습니다.

가입 (이 기기의 익명 토큰이 필요)
- POST /account/passkey/signup/options → 기기에서 패스키 만들기 → POST /account/passkey/signup
- 패스키를 못 쓰는 브라우저: POST /account/code/signup/start 로 복구 코드를 받아 저장한 뒤
  POST /account/code/signup 에 그 코드를 넣어 마칩니다.

로그인 (이 기기의 익명 토큰을 함께 보내면 그 별도 계정에 이음)
- POST /account/passkey/login/options → POST /account/passkey/login
- POST /account/code/login

계정 관리 (로그인 필요. *는 최근 본인 확인도 필요, 없으면 403 REAUTH_REQUIRED)
- GET /account, DELETE /account*, POST /account/logout, POST /account/logout-others
- POST /account/reauth/passkey/options, /account/reauth/passkey, /account/reauth/code
- POST /account/passkeys/options*, POST /account/passkeys*, DELETE /account/passkeys/{id}*
- POST /account/recovery-code*

내 별
- GET /me/stars: 가입하지 않았으면 이 기기에서 쓴 것, 가입했으면 이어진 모든 기기에서 쓴 것
"""

from typing import Literal, Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from loguru import logger

from app.api.deps import (
    client_ip_hash,
    device_anon,
    get_account_store,
    get_star_store,
    my_anon_ids,
    optional_session,
    require_anon,
    require_recent_session,
    require_session,
)
from app.core.account_tokens import (
    hash_recovery_code,
    hash_session_token,
    new_recovery_code,
    new_session_token,
)
from app.core.config import get_redis, get_settings
from app.schemas.account import (
    AccountInfo,
    LoggedOutOthers,
    MyStarsResponse,
    MyStory,
    PasskeyInfo,
    PasskeyLogin,
    PasskeyOptions,
    PasskeyResult,
    RecoveryCodeInput,
    RecoveryCodeIssued,
    RecoveryLogin,
    SessionIssued,
    SignupResult,
)
from app.schemas.post import PostResponse
from app.schemas.system import ReplyResponse
from app.services import account_erase, block_store, passkeys
from app.services.account_store import (
    AccountSession,
    AnonIdClaimed,
    PasskeyExists,
    SqliteAccountStore,
)
from app.services.passkeys import PasskeyRejected
from app.services.rate_limit import Rule, enforce
from app.services.star_store import StarStore
from app.services.star_systems import to_reply_response

router = APIRouter(prefix="/api/v1/account", tags=["account"])
me_router = APIRouter(prefix="/api/v1/me", tags=["account"])
settings = get_settings()

MAX_PASSKEYS = 10
PASSKEY_FAILED = "패스키를 확인하지 못했어요. 다시 시도해 주세요."
CODE_FAILED = "복구 코드가 맞지 않아요. 다시 확인해 주세요."
ERRORS = {
    401: {"description": "로그인이 풀림 (detail.code=SESSION_EXPIRED)"},
    403: {"description": "로그인(ACCOUNT_REQUIRED) 또는 본인 확인(REAUTH_REQUIRED)이 필요함"},
}


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _passkey_failed() -> HTTPException:
    return _error(status.HTTP_400_BAD_REQUEST, "PASSKEY_FAILED", PASSKEY_FAILED)


async def _limit_signup(redis_client: redis.Redis, ip_hash: str) -> None:
    await enforce(
        redis_client, Rule("signup:ip", ip_hash, settings.rate_limit_signup_ip_per_day, 86400)
    )


async def _limit_passkey(redis_client: redis.Redis, ip_hash: str) -> None:
    await enforce(
        redis_client, Rule("passkey:ip", ip_hash, settings.rate_limit_login_ip_per_10min, 600)
    )


async def _limit_code(redis_client: redis.Redis, ip_hash: str) -> None:
    await enforce(
        redis_client, Rule("recovery:ip", ip_hash, settings.rate_limit_recovery_ip_per_hour, 3600)
    )


async def signup_anon(
    session: Optional[AccountSession] = Depends(optional_session),
    anon_id: Optional[str] = Depends(device_anon),
) -> str:
    """
    가입할 이 기기의 익명 ID. 익명 토큰이 있어야 하므로 초대 코드·사람 확인도 그대로 거칩니다.
    """
    if not settings.signup_open:
        raise _error(status.HTTP_403_FORBIDDEN, "SIGNUP_CLOSED", "아직 가입을 받지 않아요.")
    if session is not None:
        raise _error(status.HTTP_409_CONFLICT, "ALREADY_SIGNED_IN", "이미 로그인했어요.")
    if anon_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="익명 토큰이 필요해요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return anon_id


# 가입 ---------------------------------------------------------------------


@router.post("/passkey/signup/options", response_model=PasskeyOptions)
async def passkey_signup_options(
    anon_id: str = Depends(signup_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """패스키로 가입 시작"""
    await _limit_passkey(redis_client, ip_hash)
    ceremony_id, options = await passkeys.registration_options(redis_client, "signup", anon_id)
    return PasskeyOptions(ceremony_id=ceremony_id, public_key=options)


async def _create(
    accounts: SqliteAccountStore, anon_id: str, code: str, **extra
) -> SignupResult:
    token = new_session_token()
    try:
        await accounts.create_account(
            anon_id, hash_recovery_code(code), hash_session_token(token), **extra
        )
    except AnonIdClaimed:
        raise _error(
            status.HTTP_409_CONFLICT, "ALREADY_LINKED", "이 기기는 이미 가입했어요. 로그인해 주세요."
        )
    except PasskeyExists:
        raise _error(
            status.HTTP_409_CONFLICT, "PASSKEY_EXISTS", "이미 등록한 패스키예요. 로그인해 주세요."
        )
    logger.info("계정 생성")
    return SignupResult(token=token, recovery_code=code, linked_device=True)


@router.post(
    "/passkey/signup",
    response_model=SignupResult,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"description": "패스키 확인 실패"}, 409: {"description": "이미 가입함"}},
)
async def passkey_signup(
    body: PasskeyResult,
    anon_id: str = Depends(signup_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """패스키로 가입 마치기. 이 기기의 익명 ID와 별이 계정에 이어집니다."""
    await _limit_signup(redis_client, ip_hash)
    try:
        passkey, handle = await passkeys.verify_registration(
            redis_client, "signup", anon_id, body.ceremony_id, body.credential
        )
    except PasskeyRejected:
        raise _passkey_failed()
    return await _create(
        accounts, anon_id, new_recovery_code(), user_handle=handle, passkey=passkey
    )


def _pending_code_key(anon_id: str) -> str:
    return f"signup-code:{anon_id}"


@router.post("/code/signup/start", response_model=RecoveryCodeIssued)
async def code_signup_start(
    anon_id: str = Depends(signup_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """
    복구 코드만으로 가입 시작 (패스키를 못 쓰는 브라우저). 아직 계정은 만들지 않습니다.
    코드를 저장했다고 답하면 /code/signup으로 마칩니다. 저장 전에 화면이 닫혀도 잃는 것이 없습니다.
    """
    await _limit_passkey(redis_client, ip_hash)
    code = new_recovery_code()
    await redis_client.set(_pending_code_key(anon_id), hash_recovery_code(code), ex=1800)
    return RecoveryCodeIssued(recovery_code=code)


@router.post(
    "/code/signup",
    response_model=SignupResult,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"description": "코드가 다르거나 오래됨"}, 409: {"description": "이미 가입함"}},
)
async def code_signup(
    body: RecoveryCodeInput,
    anon_id: str = Depends(signup_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """복구 코드만으로 가입 마치기. 방금 받은 코드를 그대로 보냅니다."""
    await _limit_signup(redis_client, ip_hash)
    expected = await redis_client.get(_pending_code_key(anon_id))
    if not expected or hash_recovery_code(body.recovery_code) != expected:
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "CODE_EXPIRED",
            "복구 코드가 오래됐어요. 가입을 처음부터 다시 해 주세요.",
        )
    result = await _create(accounts, anon_id, body.recovery_code)
    await redis_client.delete(_pending_code_key(anon_id))
    return result


# 로그인 -------------------------------------------------------------------


async def _sign_in(
    accounts: SqliteAccountStore,
    redis_client: redis.Redis,
    account_id: str,
    anon_id: Optional[str],
    link_device: bool,
) -> SessionIssued:
    linked = False
    if link_device and anon_id:
        linked = await accounts.link_identity(account_id, anon_id)
        if linked:
            account = await accounts.get_account(account_id)
            await block_store.move(
                redis_client,
                anon_id,
                account["main_anon_id"],
                await accounts.identities_with(anon_id),
            )
    token = new_session_token()
    await accounts.create_session(account_id, hash_session_token(token))
    return SessionIssued(token=token, linked_device=linked)


@router.post("/passkey/login/options", response_model=PasskeyOptions)
async def passkey_login_options(
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """패스키로 로그인 시작. 어떤 계정인지 묻지 않고, 기기가 가진 패스키를 고르게 합니다."""
    await _limit_passkey(redis_client, ip_hash)
    ceremony_id, options = await passkeys.authentication_options(redis_client, "login")
    return PasskeyOptions(ceremony_id=ceremony_id, public_key=options)


@router.post(
    "/passkey/login",
    response_model=SessionIssued,
    responses={400: {"description": "패스키 확인 실패"}},
)
async def passkey_login(
    body: PasskeyLogin,
    anon_id: Optional[str] = Depends(device_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """패스키로 로그인"""
    await _limit_passkey(redis_client, ip_hash)
    try:
        account_id = await passkeys.verify_authentication(
            redis_client, accounts, "login", body.ceremony_id, body.credential
        )
    except PasskeyRejected:
        raise _passkey_failed()
    return await _sign_in(accounts, redis_client, account_id, anon_id, body.link_device)


async def _account_by_code(accounts: SqliteAccountStore, code: str) -> str:
    code_hash = hash_recovery_code(code)
    account_id = await accounts.find_by_recovery(code_hash) if code_hash else None
    if account_id is None:
        raise _error(status.HTTP_400_BAD_REQUEST, "CODE_FAILED", CODE_FAILED)
    return account_id


@router.post(
    "/code/login",
    response_model=SessionIssued,
    responses={400: {"description": "복구 코드가 맞지 않음"}},
)
async def code_login(
    body: RecoveryLogin,
    anon_id: Optional[str] = Depends(device_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """복구 코드로 로그인"""
    await _limit_code(redis_client, ip_hash)
    account_id = await _account_by_code(accounts, body.recovery_code)
    return await _sign_in(accounts, redis_client, account_id, anon_id, body.link_device)


# 본인 확인 ----------------------------------------------------------------


@router.post("/reauth/passkey/options", response_model=PasskeyOptions, responses=ERRORS)
async def reauth_passkey_options(
    session: AccountSession = Depends(require_session),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """탈퇴 같은 중요한 일 전에 패스키로 한 번 더 확인"""
    await _limit_passkey(redis_client, ip_hash)
    allowed = [p["credential_id"] for p in await accounts.list_passkeys(session.account_id)]
    if not allowed:
        raise _error(status.HTTP_409_CONFLICT, "NO_PASSKEY", "등록한 패스키가 없어요.")
    ceremony_id, options = await passkeys.authentication_options(
        redis_client, "reauth", session.account_id, allowed
    )
    return PasskeyOptions(ceremony_id=ceremony_id, public_key=options)


@router.post("/reauth/passkey", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
async def reauth_passkey(
    body: PasskeyResult,
    session: AccountSession = Depends(require_session),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    await _limit_passkey(redis_client, ip_hash)
    try:
        await passkeys.verify_authentication(
            redis_client,
            accounts,
            "reauth",
            body.ceremony_id,
            body.credential,
            session.account_id,
        )
    except PasskeyRejected:
        raise _passkey_failed()
    await accounts.mark_verified(session.token_hash)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/reauth/code", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
async def reauth_code(
    body: RecoveryCodeInput,
    session: AccountSession = Depends(require_session),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """복구 코드로 한 번 더 확인"""
    await _limit_code(redis_client, ip_hash)
    if await _account_by_code(accounts, body.recovery_code) != session.account_id:
        raise _error(status.HTTP_400_BAD_REQUEST, "CODE_FAILED", CODE_FAILED)
    await accounts.mark_verified(session.token_hash)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# 계정 관리 ----------------------------------------------------------------


@router.get("", response_model=AccountInfo, responses=ERRORS)
async def get_account(
    session: AccountSession = Depends(require_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    account = await accounts.get_account(session.account_id)
    return AccountInfo(
        created_at=account["created_at"],
        recovery_created_at=account["recovery_created_at"],
        sessions=account["sessions"],
        passkeys=[PasskeyInfo(**p) for p in await accounts.list_passkeys(session.account_id)],
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
async def logout(
    session: AccountSession = Depends(require_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """이 기기에서 로그아웃. 세션 토큰은 바로 무효가 됩니다."""
    await accounts.delete_session(session.token_hash)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-others", response_model=LoggedOutOthers, responses=ERRORS)
async def logout_others(
    session: AccountSession = Depends(require_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """다른 기기를 모두 로그아웃 (기기를 잃어버렸을 때)"""
    count = await accounts.delete_other_sessions(session.account_id, session.token_hash)
    return LoggedOutOthers(logged_out=count)


@router.post("/passkeys/options", response_model=PasskeyOptions, responses=ERRORS)
async def add_passkey_options(
    session: AccountSession = Depends(require_recent_session),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """이 계정에 패스키 하나 더 등록 시작"""
    await _limit_passkey(redis_client, ip_hash)
    existing = [p["credential_id"] for p in await accounts.list_passkeys(session.account_id)]
    if len(existing) >= MAX_PASSKEYS:
        raise _error(
            status.HTTP_409_CONFLICT, "TOO_MANY_PASSKEYS", "안 쓰는 패스키를 먼저 지워 주세요."
        )
    account = await accounts.get_account(session.account_id)
    ceremony_id, options = await passkeys.registration_options(
        redis_client, "add", session.account_id, account["user_handle"], existing
    )
    return PasskeyOptions(ceremony_id=ceremony_id, public_key=options)


@router.post("/passkeys", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
async def add_passkey(
    body: PasskeyResult,
    session: AccountSession = Depends(require_recent_session),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    await _limit_passkey(redis_client, ip_hash)
    try:
        passkey, _ = await passkeys.verify_registration(
            redis_client, "add", session.account_id, body.ceremony_id, body.credential
        )
    except PasskeyRejected:
        raise _passkey_failed()
    try:
        await accounts.add_passkey(session.account_id, passkey)
    except PasskeyExists:
        raise _error(status.HTTP_409_CONFLICT, "PASSKEY_EXISTS", "이미 등록한 패스키예요.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/passkeys/{passkey_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**ERRORS, 404: {"description": "없음"}},
)
async def delete_passkey(
    passkey_id: int = Path(..., le=2**63 - 1),
    session: AccountSession = Depends(require_recent_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """패스키 지우기. 모두 지워도 복구 코드로 들어올 수 있습니다."""
    if not await accounts.delete_passkey(session.account_id, passkey_id):
        raise _error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "이미 지운 패스키예요.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/recovery-code", response_model=RecoveryCodeIssued, responses=ERRORS)
async def renew_recovery_code(
    session: AccountSession = Depends(require_recent_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """복구 코드를 새로 받습니다. 이전 코드는 바로 못 쓰게 됩니다."""
    code = new_recovery_code()
    await accounts.set_recovery(session.account_id, hash_recovery_code(code))
    return RecoveryCodeIssued(recovery_code=code)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
async def delete_account(
    stars: Literal["delete", "keep"] = Query(
        "delete", description="delete: 내 별과 이야기도 지움, keep: 글은 남기고 작성자 기록만 지움"
    ),
    session: AccountSession = Depends(require_recent_session),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
    accounts: SqliteAccountStore = Depends(get_account_store),
):
    """
    탈퇴. 되돌릴 수 없습니다. 계정·패스키·로그인 기록을 바로 지우고, 고른 대로 별을 정리합니다.
    """
    delete_stars = stars == "delete"
    anon_ids = await accounts.delete_account(session.account_id, delete_stars)
    logger.info("계정 삭제")
    try:
        await account_erase.erase(redis_client, store, anon_ids, delete_stars)
    except Exception:
        # 할 일이 남아 있어서 정리 주기에 다시 지웁니다.
        logger.exception("탈퇴 별 정리 실패, 정리 주기에 다시 시도")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# 내 별 --------------------------------------------------------------------


@me_router.get("/stars", response_model=MyStarsResponse, responses={401: ERRORS[401]})
async def my_stars(
    anon_id: str = Depends(require_anon),
    anon_ids: frozenset[str] = Depends(my_anon_ids),
    session: Optional[AccountSession] = Depends(optional_session),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """내가 띄운 별과 쓴 이야기. 사라진 별은 서버에도 남아 있지 않아 나오지 않습니다."""
    await enforce(
        redis_client, Rule("mine", anon_id, settings.rate_limit_my_stars_per_minute, 60)
    )
    stars, stories = await account_erase.my_stars(redis_client, store, anon_ids)
    return MyStarsResponse(
        stars=[PostResponse(**s) for s in stars],
        stories=[
            MyStory(
                reply=ReplyResponse(**to_reply_response(s["reply"])),
                star=PostResponse(**s["star"]),
            )
            for s in stories
        ],
        has_account=session is not None,
    )
