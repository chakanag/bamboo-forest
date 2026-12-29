"""
글 숨기기 API: "이 글 안 보기"

- POST   /api/v1/posts/{post_id}/block  이 별 하나를 숨기기
- POST   /api/v1/posts/{post_id}/replies/{reply_id}/block  이 이야기 하나를 숨기기
- GET    /api/v1/blocks                 숨긴 글 수
- DELETE /api/v1/blocks                 숨긴 글 모두 다시 보기

모두 익명 토큰이 필요합니다. 고른 글 하나에만 적용되고, 같은 사람의 다른 글은 그대로 보입니다.
"""

from typing import Optional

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

SELF_HIDE_DETAIL = "내가 쓴 글은 숨길 수 없어요."
NOT_FOUND_DETAIL = "게시글을 찾을 수 없습니다."


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)


@router.post(
    "/posts/{post_id}/block",
    response_model=BlockResponse,
    responses={404: {"description": "별이 없음"}, 400: {"description": "내 별임"}},
)
async def block_author(
    post_id: str = Depends(star_id_param),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 별 하나를 앞으로 목록·랭킹·실시간 스트림에서 보지 않습니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    author = await redis_client.hget(f"post:{post_id}", "author_id")
    if author is None:  # 살아 있는 별이 아니면 영원히 남는 별에서 찾습니다.
        star = await store.get_star(post_id)
        if star is None:
            raise _not_found()
        author = star.get("author_id")
    return await _hide(redis_client, anon_id, my_ids, author, post_id)


@router.post(
    "/posts/{post_id}/replies/{reply_id}/block",
    response_model=BlockResponse,
    responses={404: {"description": "이야기가 없음"}, 400: {"description": "내 이야기임"}},
)
async def block_reply_author(
    post_id: str = Depends(star_id_param),
    reply_id: str = Depends(reply_id_param),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 이야기 하나를 앞으로 보지 않습니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    _, replies = await ss.star_author(redis_client, store, post_id)
    reply = next((r for r in replies if r.get("id") == reply_id), None)
    if reply is None:
        raise _not_found()
    return await _hide(redis_client, anon_id, my_ids, reply.get("author_id"), reply_id)


async def _hide(
    redis_client: redis.Redis, anon_id: str, my_ids: frozenset[str], author: Optional[str], item_id: str
) -> BlockResponse:
    if author and author in my_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=SELF_HIDE_DETAIL)
    added, size = await block_store.add(redis_client, anon_id, item_id)
    return BlockResponse(
        success=added,
        already_blocked=not added,
        blocked_count=size,
        message="이 글은 이제 보이지 않아요." if added else "이미 숨긴 글이에요.",
    )


@router.get("/blocks", response_model=BlockSummary)
async def get_blocks(
    anon_id: str = Depends(require_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """숨긴 글 수"""
    return BlockSummary(blocked_count=await block_store.count(redis_client, anon_id))


@router.delete("/blocks", response_model=BlockClearResponse)
async def clear_blocks(
    anon_id: str = Depends(require_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """숨긴 글을 모두 다시 봅니다."""
    return BlockClearResponse(cleared=await block_store.clear(redis_client, anon_id))
