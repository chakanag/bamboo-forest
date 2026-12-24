"""
익명 토큰 발급 API

가입 없이 기기마다 익명 토큰 하나를 받습니다. 같은 IP에서 토큰을 무한히 만들어
1인 1회 제한을 피하지 못하도록 IP 해시 기준으로 발급 횟수를 제한합니다.

TURNSTILE_SITE_KEY·TURNSTILE_SECRET_KEY를 넣으면 발급 전에 사람 확인(Cloudflare
Turnstile)을 거칩니다. 확인 토큰 없이 부르면 403과 함께 위젯을 띄울 사이트 키를 돌려줘서,
웹은 따로 설정하지 않아도 위젯을 띄운 뒤 다시 요청할 수 있습니다.

BETA_INVITE_REQUIRED=True(클로즈드 베타)이면 초대 코드도 있어야 합니다. 코드 없이 부르면
403 INVITE_REQUIRED, 쓸 수 없는 코드면 403 INVITE_INVALID입니다. 코드 확인은 사람 확인을
통과한 뒤에 하고, 맞으면 그 코드의 사용 횟수를 하나 올립니다. 이미 받은 토큰은 그대로 씁니다.
"""

from typing import Optional

import redis.asyncio as redis
from fastapi import APIRouter, Body, Depends, HTTPException, status
from loguru import logger

from app.api.deps import client_ip_hash, get_beta_store
from app.core.anon import issue_token
from app.core.config import get_redis, get_settings
from app.schemas.post import (
    AnonTokenRequest,
    AnonTokenResponse,
    HumanCheckDetail,
    HumanCheckRequiredResponse,
)
from app.schemas.beta import BetaInfo, InviteRequiredDetail
from app.services import metrics
from app.services.beta_store import SqliteBetaStore
from app.services.human_check import HumanCheckUnavailable, verify_turnstile
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = get_settings()

HUMAN_CHECK_MESSAGE = "사람인지 한 번만 확인할게요."
HUMAN_CHECK_RETRY_MESSAGE = "사람 확인이 끝나지 않았어요. 다시 시도해 주세요."
HUMAN_CHECK_UNAVAILABLE_MESSAGE = "지금은 사람 확인을 할 수 없어요. 잠시 후 다시 시도해 주세요."
INVITE_REQUIRED_MESSAGE = "지금은 초대받은 분만 별을 띄울 수 있어요. 초대 코드를 넣어 주세요."
INVITE_INVALID_MESSAGE = "쓸 수 없는 초대 코드예요. 코드를 다시 확인해 주세요."


def _invite_error(code: str, message: str) -> HTTPException:
    detail = InviteRequiredDetail(code=code, message=message)
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail.model_dump())


@router.get("/beta", response_model=BetaInfo)
async def beta_info():
    """베타 설정. 웹은 이것을 보고 처음부터 초대 코드 안내를 띄웁니다."""
    return BetaInfo(
        invite_required=settings.beta_invite_required,
        signup_open=settings.signup_open,
        signup_opens_on=None if settings.signup_open else settings.accounts_open_on,
    )


def _human_check_required(message: str) -> HTTPException:
    detail = HumanCheckDetail(site_key=settings.turnstile_site_key or "", message=message)
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail.model_dump())


@router.post(
    "/anonymous",
    response_model=AnonTokenResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {
            "model": HumanCheckRequiredResponse,
            "description": (
                "사람 확인이 필요하거나 실패함. 초대 코드가 필요하거나 맞지 않을 때도 403이며 "
                "detail.code가 INVITE_REQUIRED 또는 INVITE_INVALID입니다."
            ),
        },
        503: {"description": "사람 확인 서버에 닿지 못함"},
    },
)
async def create_anonymous_token(
    body: Optional[AnonTokenRequest] = Body(None),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    beta_store: SqliteBetaStore = Depends(get_beta_store),
):
    """익명 토큰 발급. 기기에 저장해 두고 Authorization: Bearer 헤더로 보내세요."""
    check_token = body.turnstile_token if body else None
    invite_code = (body.invite_code or "").strip() if body else ""
    if settings.turnstile_enabled and not check_token:
        # 위젯을 띄우라는 안내만 하는 응답이라 발급 횟수에는 세지 않습니다.
        raise _human_check_required(HUMAN_CHECK_MESSAGE)
    if settings.beta_invite_required and not invite_code:
        # 코드 입력 화면을 띄우라는 안내라 발급 횟수에는 세지 않습니다.
        raise _invite_error("INVITE_REQUIRED", INVITE_REQUIRED_MESSAGE)

    await enforce(
        redis_client,
        Rule("token", ip_hash, settings.rate_limit_token_per_hour, 3600),
        Rule("token:d", ip_hash, settings.rate_limit_token_per_day, 86400),
    )

    if settings.turnstile_enabled:
        try:
            result = await verify_turnstile(check_token, settings)
        except HumanCheckUnavailable as exc:
            logger.warning(f"사람 확인 서버 문제: {exc}")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "HUMAN_CHECK_UNAVAILABLE",
                    "message": HUMAN_CHECK_UNAVAILABLE_MESSAGE,
                },
            )
        if not result.success:
            logger.info(f"사람 확인 거절: {result.error_codes}")
            raise _human_check_required(HUMAN_CHECK_RETRY_MESSAGE)

    if settings.beta_invite_required:
        # 틀린 코드도 위 발급 횟수 제한에 세므로 코드를 마구 넣어 보며 찾기 어렵습니다.
        if not await beta_store.redeem_invite(invite_code):
            raise _invite_error("INVITE_INVALID", INVITE_INVALID_MESSAGE)

    anon_id, token = issue_token()
    await metrics.record(redis_client, "new_devices", anon_id)
    if settings.beta_invite_required:
        await metrics.record(redis_client, "invites_used")
    return AnonTokenResponse(token=token)
