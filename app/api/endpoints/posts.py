"""
별(게시글) API 엔드포인트

별 생성, 조회, 공감, 신고, 랭킹, 영원히 남는 별 목록을 제공합니다.

- 읽기(목록·상세·랭킹·영원히 남는 별)는 토큰 없이 됩니다.
- 작성·공감·신고는 익명 토큰이 필요합니다.
- 상세 조회는 토큰이 있을 때만, 익명 ID당 한 번 조회수와 점수를 올립니다.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import redis.asyncio as redis
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from loguru import logger

from app.api.deps import (
    client_ip_hash,
    get_blocklist_store,
    get_star_store,
    optional_anon,
    require_anon,
    star_id_param,
)
from app.core.config import get_redis, get_settings
from app.schemas.post import (
    ContentRejectedResponse,
    PostCreate,
    PostCreateResponse,
    PostListResponse,
    PostRecommendResponse,
    PostReportResponse,
    PostResponse,
    PostStatus,
    SupportNotice,
)
from app.services import block_store
from app.services import events
from app.services import ip_quota
from app.services import metrics
from app.services import star_systems
from app.services import redis_service as rs
from app.services.ai_service import AIService
from app.services.blocklist_store import BlocklistStore
from app.services.lifecycle import migrate_promoted, star_to_post
from app.services.moderation import Moderator, get_moderator
from app.services.rate_limit import Rule, enforce
from app.services.redis_service import RedisService, brightness
from app.services.star_store import StarStore

router = APIRouter(prefix="/api/v1/posts", tags=["posts"])
settings = get_settings()

MAX_PAGE = 1_000_000
NOT_FOUND_DETAIL = "게시글을 찾을 수 없습니다."
NETWORK_RECOMMEND_MESSAGE = (
    "같은 네트워크에서 이 별에 공감한 사람이 많아서 이번 공감은 반영하지 않았어요."
)
NETWORK_REPORT_MESSAGE = (
    "같은 네트워크에서 이 별을 신고한 사람이 많아서 이번 신고는 반영하지 않았어요."
)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)


def _server_error(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=detail)


async def _reaction_limit(redis_client: redis.Redis, anon_id: str) -> None:
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )


@router.post(
    "/",
    response_model=PostCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ContentRejectedResponse, "description": "모더레이션으로 거절됨"},
        503: {"model": ContentRejectedResponse, "description": "모더레이션을 할 수 없어 거절됨"},
    },
)
async def create_post(
    background_tasks: BackgroundTasks,
    post: PostCreate,
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    moderator: Moderator = Depends(get_moderator),
    blocklist_store: BlocklistStore = Depends(get_blocklist_store),
):
    """
    새 별 만들기. 띄우기 전에 모더레이션을 거치고, AI 태깅은 백그라운드에서 처리됩니다.
    자해·자살 관련 글은 막지 않고 응답의 support에 도움 안내를 싣습니다.
    """
    await enforce(
        redis_client,
        Rule("post:m", anon_id, settings.rate_limit_post_per_minute, 60),
        Rule("post:h", anon_id, settings.rate_limit_post_per_hour, 3600),
        Rule("post:ip", ip_hash, settings.rate_limit_post_ip_per_minute, 60),
    )

    verdict = await moderator.check(
        post.content, blocklist_store=blocklist_store, redis_client=redis_client
    )
    if not verdict.allowed:
        status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if verdict.reason == "moderation_unavailable"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(
            status_code=status_code,
            detail={
                "code": "CONTENT_REJECTED",
                "reason": verdict.reason,
                "message": verdict.message,
            },
        )

    try:
        redis_service = RedisService(redis_client)
        post_data = await redis_service.create_post(
            post.content, tags=[], author_id=anon_id, content_type=post.content_type
        )

        if settings.ai_tagging_enabled:
            ai_service = AIService(redis_client)
            background_tasks.add_task(ai_service.tag_post, post_data["id"], post_data["content"])

        await events.publish(redis_client, events.STAR_BORN, post_data)
        await metrics.record(redis_client, "stars", anon_id)

        support = (
            SupportNotice(message=verdict.support.message, phone=verdict.support.phone)
            if verdict.support
            else None
        )
        return PostCreateResponse(**post_data, support=support)

    except Exception:
        logger.exception("게시글 생성 실패")
        raise _server_error("게시글 생성에 실패했습니다.")


@router.get("/", response_model=PostListResponse)
async def get_posts(
    page: int = Query(1, ge=1, le=MAX_PAGE),
    per_page: int = Query(20, ge=1),
    anon_id: Optional[str] = Depends(optional_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """살아 있는 별 목록 (최신순). 토큰이 있으면 차단한 사람의 별은 뺍니다."""
    try:
        per_page = min(per_page, 100)  # 최대 100개 제한
        result = await RedisService(redis_client).get_active_posts(page, per_page)
        blocked = await block_store.blocked_authors(redis_client, anon_id)
        if blocked:
            posts = result["posts"]
            authors = await block_store.live_authors(redis_client, [p["id"] for p in posts])
            kept = block_store.drop_blocked(posts, authors, blocked)
            result = {**result, "posts": kept, "total": result["total"] - (len(posts) - len(kept))}
        return PostListResponse(**result)

    except Exception:
        logger.exception("게시글 목록 조회 실패")
        raise _server_error("게시글 목록 조회에 실패했습니다.")


@router.get("/permanent", response_model=PostListResponse)
async def get_permanent_posts(
    page: int = Query(1, ge=1, le=MAX_PAGE),
    per_page: int = Query(20, ge=1),
    anon_id: Optional[str] = Depends(optional_anon),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """영원히 남는 별 목록 (별자리, 최근 승격순). 토큰이 있으면 차단한 사람의 별은 뺍니다."""
    try:
        per_page = min(per_page, 100)
        stars, total = await store.list_stars(page, per_page)
        blocked = await block_store.blocked_authors(redis_client, anon_id)
        if blocked:
            authors = {s["id"]: s.get("author_id") for s in stars if s.get("author_id")}
            kept = block_store.drop_blocked(stars, authors, blocked)
            total -= len(stars) - len(kept)
            stars = kept
        return PostListResponse(
            posts=[PostResponse(**star_to_post(s)) for s in stars],
            total=total,
            page=page,
            per_page=per_page,
        )

    except Exception:
        logger.exception("영원히 남는 별 목록 조회 실패")
        raise _server_error("영원히 남는 별 목록 조회에 실패했습니다.")


async def _current_post(
    redis_service: RedisService, store: StarStore, post_id: str
) -> PostResponse:
    """반응을 반영하지 않을 때 돌려줄 지금 상태. 없으면 404입니다."""
    post = await redis_service.get_post(post_id)
    if post:
        return PostResponse(**post)
    star = await store.get_star(post_id)
    if star is None:
        raise _not_found()
    return PostResponse(**star_to_post(star))


async def _settle_promotion(redis_service: RedisService, store: StarStore, post_id: str) -> None:
    """승격된 별을 바로 영구 저장소로 옮겨 봅니다. 실패해도 정리 주기에 다시 시도됩니다."""
    await migrate_promoted(redis_service, store, [post_id])


def _engagement_update(post_id: str, result: rs.Engagement, counter: str) -> dict:
    """살아 있는 별의 조회·공감 결과를 star.updated 이벤트 data로 만듭니다."""
    ttl = max(0, result.ttl)
    return {
        "id": post_id,
        counter: result.count,
        "score": result.score,
        "brightness": brightness(result.score, PostStatus.ACTIVE.value),
        "ttl_seconds": ttl,
        "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat(),
    }


async def _publish_permanent(
    redis_client: redis.Redis, redis_service: RedisService, store: StarStore, post_id: str
) -> None:
    """영원히 남는 별이 된 별 전체를 star.permanent로 알립니다."""
    try:
        post = await redis_service.get_post(post_id)
        if post is None:
            star = await store.get_star(post_id)
            post = star_to_post(star) if star else None
    except Exception:
        logger.exception(f"승격 이벤트용 별 조회 실패: {post_id}")
        return
    if post is not None:
        await events.publish(redis_client, events.STAR_PERMANENT, post)


@router.get("/{post_id}", response_model=PostResponse)
async def get_post(
    post_id: str = Depends(star_id_param),
    anon_id: Optional[str] = Depends(optional_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    별 상세. 토큰이 있으면 익명 ID당 한 번 조회수와 점수가 오릅니다.
    같은 네트워크에서 이 별의 조회가 이미 여러 번 반영됐으면 별만 보여 주고 세지 않습니다.
    """
    try:
        redis_service = RedisService(redis_client)

        if anon_id and not await ip_quota.take(redis_client, "view", post_id, ip_hash):
            anon_id = None
        counted = False

        if anon_id:
            engagement = await redis_service.view_post(post_id, anon_id)
            if engagement.code == rs.OK:
                counted = True
                await metrics.record(redis_client, "views", anon_id)
            else:
                await metrics.touch(redis_client, anon_id)
            if engagement.promoted or engagement.code == rs.PENDING_PERMANENT:
                await _settle_promotion(redis_service, store, post_id)
            if engagement.promoted:
                await _publish_permanent(redis_client, redis_service, store, post_id)
            elif engagement.code == rs.OK:
                await events.publish(
                    redis_client,
                    events.STAR_UPDATED,
                    _engagement_update(post_id, engagement, "views"),
                )

        post = await redis_service.get_post(post_id)
        if post:  # 살아 있는 별, 또는 승격됐지만 아직 옮기지 못한 별
            if anon_id and not counted:
                await ip_quota.give_back(redis_client, "view", post_id, ip_hash)
            return PostResponse(**post)

        # Redis에 없으면 영원히 남는 별일 수 있습니다.
        if anon_id:
            viewed = await store.react(post_id, anon_id, "view", settings.report_blind_threshold)
            if viewed.found and not viewed.duplicate:
                counted = True
                await metrics.record(redis_client, "views", anon_id)
                await events.publish(
                    redis_client, events.STAR_UPDATED, {"id": post_id, "views": viewed.views}
                )
        if anon_id and not counted:
            await ip_quota.give_back(redis_client, "view", post_id, ip_hash)
        star = await store.get_star(post_id)
        if star is None:
            raise _not_found()
        return PostResponse(**star_to_post(star))

    except HTTPException:
        raise
    except Exception:
        logger.exception(f"게시글 조회 실패: {post_id}")
        raise _server_error("게시글 조회에 실패했습니다.")


@router.post("/{post_id}/recommend", response_model=PostRecommendResponse)
async def recommend_post(
    post_id: str = Depends(star_id_param),
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    공감. 익명 ID당 한 번만 반영되고, 공감마다 밝기 점수가 올라 수명이 늘어납니다.
    점수가 기준에 닿으면 영원히 남는 별이 됩니다.
    같은 네트워크(IP)에서 한 별에 반영하는 공감 수에는 상한이 있습니다.
    """
    await _reaction_limit(redis_client, anon_id)
    try:
        redis_service = RedisService(redis_client)
        if not await ip_quota.take(redis_client, "recommend", post_id, ip_hash):
            current = await _current_post(redis_service, store, post_id)
            return PostRecommendResponse(
                success=False,
                recommendations=current.recommendations,
                ttl_seconds=current.ttl_seconds,
                score=current.score,
                brightness=current.brightness,
                is_permanent=current.status == PostStatus.PERMANENT,
                message=NETWORK_RECOMMEND_MESSAGE,
            )
        result = await redis_service.recommend_post(post_id, anon_id)
        if result.code in (rs.DUPLICATE, rs.BLINDED):
            await ip_quota.give_back(redis_client, "recommend", post_id, ip_hash)
        if result.code == rs.OK:
            await metrics.record(redis_client, "recommends", anon_id)

        if result.code == rs.BLINDED:
            return PostRecommendResponse(
                success=False,
                recommendations=result.count,
                ttl_seconds=max(0, result.ttl),
                score=result.score,
                brightness=brightness(result.score, PostStatus.BLINDED.value),
                message="블라인드된 게시글은 추천할 수 없습니다.",
            )

        if result.code in (rs.OK, rs.DUPLICATE):
            if result.promoted:
                await _settle_promotion(redis_service, store, post_id)
                await _publish_permanent(redis_client, redis_service, store, post_id)
            elif result.code == rs.OK:
                await events.publish(
                    redis_client,
                    events.STAR_UPDATED,
                    _engagement_update(post_id, result, "recommendations"),
                )
            duplicate = result.code == rs.DUPLICATE
            message = None
            if result.promoted:
                message = "영원히 남는 별이 되었어요!"
            elif duplicate:
                message = "이미 공감한 별이에요."
            status_value = (
                PostStatus.PERMANENT.value if result.promoted else PostStatus.ACTIVE.value
            )
            return PostRecommendResponse(
                success=not duplicate,
                already_recommended=duplicate,
                recommendations=result.count,
                ttl_seconds=max(0, result.ttl),
                score=result.score,
                brightness=brightness(result.score, status_value),
                is_permanent=result.promoted,
                promoted=result.promoted,
                message=message,
            )

        # 영원히 남는 별 (옮기는 중이면 먼저 옮깁니다)
        if result.code == rs.PENDING_PERMANENT:
            await _settle_promotion(redis_service, store, post_id)
        stored = await store.react(post_id, anon_id, "recommend", settings.report_blind_threshold)
        if not stored.found or stored.duplicate or stored.status == PostStatus.BLINDED.value:
            await ip_quota.give_back(redis_client, "recommend", post_id, ip_hash)
        if not stored.found:
            raise _not_found()
        if not stored.duplicate and stored.status != PostStatus.BLINDED.value:
            await metrics.record(redis_client, "recommends", anon_id)
        if stored.status == PostStatus.BLINDED.value:
            return PostRecommendResponse(
                success=False,
                recommendations=stored.recommendations,
                ttl_seconds=0,
                score=stored.score,
                message="블라인드된 게시글은 추천할 수 없습니다.",
            )
        if not stored.duplicate:
            await events.publish(
                redis_client,
                events.STAR_UPDATED,
                {"id": post_id, "recommendations": stored.recommendations, "score": stored.score},
            )
        return PostRecommendResponse(
            success=not stored.duplicate,
            already_recommended=stored.duplicate,
            recommendations=stored.recommendations,
            ttl_seconds=0,
            score=stored.score,
            brightness=1.0,
            is_permanent=True,
            message="이미 공감한 별이에요." if stored.duplicate else None,
        )

    except HTTPException:
        raise
    except Exception:
        logger.exception(f"게시글 추천 실패: {post_id}")
        raise _server_error("게시글 추천에 실패했습니다.")


async def _drop_links(redis_client: redis.Redis, post_id: str) -> None:
    """가려진 별에 걸린 행성계 사이의 선을 지웁니다."""
    if await star_systems.remove_links_of(redis_client, post_id):
        await events.publish(redis_client, events.COSMOS_UPDATED, {})


def _report_message(newly_blinded: bool, duplicate: bool) -> str:
    if duplicate:
        return "이미 신고한 별이에요."
    if newly_blinded:
        return f"{settings.report_blind_threshold}번째 신고로 게시글이 블라인드되었습니다."
    return "게시글이 신고되었습니다."


@router.post("/{post_id}/report", response_model=PostReportResponse)
async def report_post(
    post_id: str = Depends(star_id_param),
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    신고. 익명 ID당 한 번만 셉니다. 기준 수에 닿으면 블라인드됩니다.
    같은 네트워크(IP)에서 한 별에 반영하는 신고 수에는 상한이 있습니다.
    """
    await _reaction_limit(redis_client, anon_id)
    try:
        redis_service = RedisService(redis_client)
        if not await ip_quota.take(redis_client, "report", post_id, ip_hash):
            current = await _current_post(redis_service, store, post_id)
            return PostReportResponse(
                success=False, reports=current.reports, message=NETWORK_REPORT_MESSAGE
            )
        outcome = await redis_service.report_post(post_id, anon_id)
        if outcome.code in (rs.DUPLICATE, rs.BLINDED):
            await ip_quota.give_back(redis_client, "report", post_id, ip_hash)
        if outcome.code == rs.OK:
            await metrics.record(redis_client, "reports", anon_id)

        if outcome.code in (rs.OK, rs.DUPLICATE):
            duplicate = outcome.code == rs.DUPLICATE
            if outcome.newly_blinded:
                await events.publish(redis_client, events.STAR_BLINDED, {"id": post_id})
                await _drop_links(redis_client, post_id)
            elif not duplicate:
                await events.publish(
                    redis_client, events.STAR_UPDATED, {"id": post_id, "reports": outcome.reports}
                )
            return PostReportResponse(
                success=not duplicate,
                already_reported=duplicate,
                reports=outcome.reports,
                message=_report_message(outcome.newly_blinded, duplicate),
            )

        if outcome.code == rs.PENDING_PERMANENT:
            await _settle_promotion(redis_service, store, post_id)
        stored = await store.react(post_id, anon_id, "report", settings.report_blind_threshold)
        if not stored.found or stored.duplicate:
            await ip_quota.give_back(redis_client, "report", post_id, ip_hash)
        if not stored.found:
            raise _not_found()
        if not stored.duplicate:
            await metrics.record(redis_client, "reports", anon_id)
        if stored.newly_blinded:
            logger.warning(f"영원히 남는 별 블라인드됨: {post_id}")
            await events.publish(redis_client, events.STAR_BLINDED, {"id": post_id})
            await _drop_links(redis_client, post_id)
        elif not stored.duplicate:
            await events.publish(
                redis_client, events.STAR_UPDATED, {"id": post_id, "reports": stored.reports}
            )
        return PostReportResponse(
            success=not stored.duplicate,
            already_reported=stored.duplicate,
            reports=stored.reports,
            message=_report_message(stored.newly_blinded, stored.duplicate),
        )

    except HTTPException:
        raise
    except Exception:
        logger.exception(f"게시글 신고 실패: {post_id}")
        raise _server_error("게시글 신고에 실패했습니다.")


@router.get("/ranking/{rank_type}", response_model=list[PostResponse])
async def get_ranking(
    rank_type: Literal["views", "recs"] = "views",
    limit: int = Query(10, ge=1),
    anon_id: Optional[str] = Depends(optional_anon),
    redis_client: redis.Redis = Depends(get_redis),
):
    """살아 있는 별의 조회수·공감수 랭킹. 토큰이 있으면 차단한 사람의 별은 뺍니다."""
    try:
        limit = min(limit, 50)  # 최대 50개 제한
        ranking = await RedisService(redis_client).get_ranking(rank_type, limit)
        posts = [item["post"] for item in ranking]
        blocked = await block_store.blocked_authors(redis_client, anon_id)
        if blocked:
            authors = await block_store.live_authors(redis_client, [p["id"] for p in posts])
            posts = block_store.drop_blocked(posts, authors, blocked)
        return [PostResponse(**post) for post in posts]

    except Exception:
        logger.exception(f"랭킹 조회 실패: {rank_type}")
        raise _server_error("랭킹 조회에 실패했습니다.")
