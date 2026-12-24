"""
별의 일생: 살아 있는 별(Redis) → 영원히 남는 별(영구 저장소)

점수가 기준에 닿은 별은 Redis에서 TTL이 풀린 채 승격 대기열에 들어갑니다.
migrate_promoted가 영구 저장소에 저장하고 나서야 Redis에서 지우므로,
저장이 실패해도 별은 사라지지 않고 다음 정리 주기에 다시 시도됩니다.
"""

from typing import Iterable, Optional

from loguru import logger

from app.schemas.post import PostStatus
from app.services import metrics, star_systems
from app.services.redis_service import PROMOTE_KEY, RedisService
from app.services.star_store import StarStore


async def migrate_promoted(
    redis_service: RedisService,
    store: StarStore,
    post_ids: Optional[Iterable[str]] = None,
) -> int:
    """승격 대기열의 별을 영구 저장소로 옮깁니다. 옮긴 수를 돌려줍니다."""
    ids = list(post_ids) if post_ids is not None else await redis_service.pending_promotions()
    moved = 0
    for post_id in ids:
        try:
            star, reactions = await redis_service.load_for_promotion(post_id)
            if star is None:
                # 이미 옮겨졌거나 사라진 별: 대기열에서만 빼면 됩니다.
                await redis_service.redis.zrem(PROMOTE_KEY, post_id)
                continue
            await store.save_star(star, reactions)
            # 이야기(행성)도 별과 함께 영원히 남습니다.
            replies, reply_reactions = await star_systems.load_replies_for_promotion(
                redis_service.redis, post_id
            )
            if replies:
                await store.save_replies(post_id, replies, reply_reactions)
            await redis_service.drop_promoted(post_id)
            await metrics.record(redis_service.redis, "permanent")
            moved += 1
            logger.info(f"영원히 남는 별 저장 완료: {post_id}")
        except Exception:
            logger.exception(f"영구 저장 실패, 다음 주기에 다시 시도: {post_id}")
    return moved


def star_to_post(star: dict) -> dict:
    """영구 저장소의 별을 API 응답 형태로 바꿉니다."""
    status = star.get("status", PostStatus.PERMANENT.value)
    blinded = status == PostStatus.BLINDED.value
    return {
        "id": star["id"],
        "content_type": star.get("content_type") or "text",
        "content": "" if blinded else star.get("content", ""),
        "created_at": star["created_at"],
        "ttl_seconds": 0,
        "expires_at": None,
        "tags": [] if blinded else [str(t) for t in star.get("tags") or []],
        "views": int(star.get("views", 0)),
        "recommendations": int(star.get("recommendations", 0)),
        "reports": int(star.get("reports", 0)),
        "score": int(star.get("score", 0)),
        "brightness": 1.0,
        "status": status,
        "planets": int(star.get("planets") or 0),
    }
