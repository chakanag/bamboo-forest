"""
익명 토큰 발급 API

가입 없이 기기마다 익명 토큰 하나를 받습니다. 같은 IP에서 토큰을 무한히 만들어
1인 1회 제한을 피하지 못하도록 IP 해시 기준으로 발급 횟수를 제한합니다.

TURNSTILE_SITE_KEY·TURNSTILE_SECRET_KEY를 넣으면 발급 전에 사람 확인(Cloudflare
Turnstile)을 거칩니다. 확인 토큰 없이 부르면 403과 함께 위젯을 띄울 사이트 키를 돌려줘서,
웹은 따로 설정하지 않아도 위젯을 띄운 뒤 다시 요청할 수 있습니다.
"""

from typing import Optional

import redis.asyncio as redis
from fastapi import APIRouter, Body, Depends, HTTPException, status
from loguru import logger

from app.api.deps import client_ip_hash
from app.core.anon import issue_token
from app.core.config import get_redis, get_settings
from app.schemas.post import (
    AnonTokenRequest,
    AnonTokenResponse,
    HumanCheckDetail,
    HumanCheckRequiredResponse,
)
from app.services.human_check import HumanCheckUnavailable, verify_turnstile
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = get_settings()

HUMAN_CHECK_MESSAGE = "사람인지 한 번만 확인할게요."
HUMAN_CHECK_RETRY_MESSAGE = "사람 확인이 끝나지 않았어요. 다시 시도해 주세요."
HUMAN_CHECK_UNAVAILABLE_MESSAGE = "지금은 사람 확인을 할 수 없어요. 잠시 후 다시 시도해 주세요."


def _human_check_required(message: str) -> HTTPException:
    detail = HumanCheckDetail(site_key=settings.turnstile_site_key or "", message=message)
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail.model_dump())


@router.post(
    "/anonymous",
    response_model=AnonTokenResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"model": HumanCheckRequiredResponse, "description": "사람 확인이 필요하거나 실패함"},
        503: {"description": "사람 확인 서버에 닿지 못함"},
    },
)
async def create_anonymous_token(
    body: Optional[AnonTokenRequest] = Body(None),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """익명 토큰 발급. 기기에 저장해 두고 Authorization: Bearer 헤더로 보내세요."""
    check_token = body.turnstile_token if body else None
    if settings.turnstile_enabled and not check_token:
        # 위젯을 띄우라는 안내만 하는 응답이라 발급 횟수에는 세지 않습니다.
        raise _human_check_required(HUMAN_CHECK_MESSAGE)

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

    _, token = issue_token()
    return AnonTokenResponse(token=token)
