"""
의견 보내기 API (버그 신고·제안)

베타 테스터가 화면 아래 "의견 보내기"로 남깁니다. 익명 토큰이 있어야 보낼 수 있고
(클로즈드 베타에서는 초대받은 사람만), 익명 ID와 IP는 저장하지 않습니다.
속도 제한에만 잠깐 씁니다. 의견은 FEEDBACK_RETENTION_DAYS가 지나면 자동으로 지워집니다.
"""

import redis.asyncio as redis
from fastapi import APIRouter, Depends, status

from app.api.deps import client_ip_hash, get_beta_store, require_anon
from app.core.config import get_redis, get_settings
from app.schemas.beta import FeedbackCreate, FeedbackCreated
from app.services import metrics
from app.services.beta_store import SqliteBetaStore
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])
settings = get_settings()


@router.post("", response_model=FeedbackCreated, status_code=status.HTTP_201_CREATED)
async def send_feedback(
    body: FeedbackCreate,
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """의견 보내기. 답장이 필요하면 개인정보처리방침의 연락처로 따로 보내 달라고 안내합니다."""
    await enforce(
        redis_client,
        Rule("feedback", anon_id, settings.rate_limit_feedback_per_hour, 3600),
        Rule("feedback:ip", ip_hash, settings.rate_limit_feedback_ip_per_hour, 3600),
    )
    record = await store.add_feedback(body.kind, body.message, body.page)
    await metrics.record(redis_client, "feedback", anon_id)
    return FeedbackCreated(id=record["id"])
