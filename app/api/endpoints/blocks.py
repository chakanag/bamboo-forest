"""
사용자 차단 API: "이 별을 쓴 사람 글 안 보기"

- POST   /api/v1/posts/{post_id}/block  이 별을 쓴 사람을 차단
- POST   /api/v1/posts/{post_id}/replies/{reply_id}/block  이 이야기를 쓴 사람을 차단
- GET    /api/v1/blocks                 차단한 사람 수
- DELETE /api/v1/blocks                 차단 모두 풀기

모두 익명 토큰이 필요합니다. 누구를 차단했는지는 응답에 싣지 않습니다(익명성 유지).
"""

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    get_star_store,
    my_anon_ids,
    reply_id_param,
    require_anon,
    star_id_param,
)
from app.core.config import get_redis, get_settings
from app.schemas.block import BlockClearResponse, BlockResponse, BlockSummary
from app.services import block_store
from app.services import star_systems as ss
from app.services.rate_limit import Rule, enforce
from app.services.star_store import StarStore

router = APIRouter(prefix="/api/v1", tags=["blocks"])
settings = get_settings()

SELF_BLOCK_DETAIL = "내가 쓴 별은 차단할 수 없어요."
TOO_MANY_DETAIL = "차단할 수 있는 사람 수를 넘었어요. 설정에서 차단을 풀고 다시 시도해 주세요."
NOT_FOUND_DETAIL = "게시글을 찾을 수 없습니다."


@router.post(
    "/posts/{post_id}/block",
    response_model=BlockResponse,
    responses={404: {"description": "별이 없음"}, 400: {"description": "내 별이거나 상한 초과"}},
)
async def block_author(
    post_id: str = Depends(star_id_param),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 별을 쓴 사람의 별과 이야기를 앞으로 목록·랭킹·실시간 스트림에서 보지 않습니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    author = await block_store.author_of(redis_client, store, post_id)
    return await _block(redis_client, anon_id, my_ids, author)


@router.post(
    "/posts/{post_id}/replies/{reply_id}/block",
    response_model=BlockResponse,
    responses={404: {"description": "이야기가 없음"}, 400: {"description": "내 이야기거나 상한 초과"}},
)
async def block_reply_author(
    post_id: str = Depends(star_id_param),
    reply_id: str = Depends(reply_id_param),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 이야기를 쓴 사람의 별과 이야기를 앞으로 보지 않습니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    _, replies = await ss.star_author(redis_client, store, post_id)
    author = next((r.get("author_id") for r in replies if r.get("id") == reply_id), None)
    return await _block(redis_client, anon_id, my_ids, author)


async def _block(
    redis_client: redis.Redis, anon_id: str, my_ids: frozenset[str], author
) -> BlockResponse:
    if author is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    if author in my_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=SELF_BLOCK_DETAIL)

    blocked = await block_store.blocked_authors(redis_client, anon_id)
    if author in blocked:
        return BlockResponse(
            success=False,
            already_blocked=True,
            blocked_count=len(blocked),
            message="이미 차단한 사람이에요.",
        )
    if len(blocked) >= block_store.MAX_BLOCKS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=TOO_MANY_DETAIL)

    _, size = await block_store.add(redis_client, anon_id, author)
    return BlockResponse(
        success=True,
        blocked_count=size,
        message="이 사람의 별은 이제 보이지 않아요.",
    )


@router.get("/blocks", response_model=BlockSummary)
async def get_blocks(
    anon_id: str = Depends(require_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """차단한 사람 수"""
    return BlockSummary(blocked_count=await block_store.count(redis_client, anon_id))


@router.delete("/blocks", response_model=BlockClearResponse)
async def clear_blocks(
    anon_id: str = Depends(require_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """차단을 모두 풉니다."""
    return BlockClearResponse(cleared=await block_store.clear(redis_client, anon_id))
