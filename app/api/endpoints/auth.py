"""
익명 토큰 발급 API

가입 없이 기기마다 익명 토큰 하나를 받습니다. 같은 IP에서 토큰을 무한히 만들어
1인 1회 제한을 피하지 못하도록 IP 해시 기준으로 발급 횟수를 제한합니다.
(사람 확인(Turnstile 등)은 웹 단계에서 이 엔드포인트 앞에 붙입니다.)
"""

import redis.asyncio as redis
from fastapi import APIRouter, Depends, status

from app.api.deps import client_ip_hash
from app.core.anon import issue_token
from app.core.config import get_redis, get_settings
from app.schemas.post import AnonTokenResponse
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = get_settings()


@router.post(
    "/anonymous",
    response_model=AnonTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_anonymous_token(
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """익명 토큰 발급. 기기에 저장해 두고 Authorization: Bearer 헤더로 보내세요."""
    await enforce(
        redis_client,
        Rule("token", ip_hash, settings.rate_limit_token_per_hour, 3600),
    )
    _, token = issue_token()
    return AnonTokenResponse(token=token)
