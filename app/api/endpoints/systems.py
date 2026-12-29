"""
행성계·은하 API

- GET  /api/v1/posts/{id}/replies                       별에 이어 쓴 이야기(행성) 목록
- POST /api/v1/posts/{id}/replies                       이야기 쓰기 (모더레이션·속도 제한)
- POST /api/v1/posts/{id}/replies/{reply_id}/recommend  이야기 공감 (익명 ID당 한 번)
- POST /api/v1/posts/{id}/replies/{reply_id}/report     이야기 신고 (익명 ID당 한 번)
- GET  /api/v1/posts/{id}/links                         행성계의 선 (별지기에게는 요청도)
- GET  /api/v1/posts/{id}/links/suggestions             이어 볼 만한 행성계 추천
- POST /api/v1/posts/{id}/links                         다른 행성계에 잇기 요청 (별지기만)
- POST /api/v1/posts/{id}/links/{other}/accept          받은 요청 받아들이기 (별지기만)
- DELETE /api/v1/posts/{id}/links/{other}               요청 거절·취소, 선 끊기 (별지기만)
- GET  /api/v1/cosmos                                   우주 전체의 선과 은하

이야기는 따로 수명이 없고 부모 별과 함께 삽니다. 규칙은 app/services/star_systems.py에
적혀 있습니다.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from loguru import logger

from app.api.deps import (
    client_ip_hash,
    get_blocklist_store,
    get_star_store,
    is_valid_id,
    my_anon_ids,
    optional_anon,
    require_anon,
)
from app.core.config import get_redis, get_settings
from app.schemas.post import ContentRejectedResponse, PostResponse, PostStatus, SupportNotice
from app.schemas.system import (
    CosmosResponse,
    LinkCreate,
    LinkItem,
    LinkListResponse,
    LinkResponse,
    LinkSuggestion,
    LinkSuggestionResponse,
    ReplyCreate,
    ReplyCreateResponse,
    ReplyListResponse,
    ReplyReactResponse,
    ReplyResponse,
    StarAfterReply,
)
from app.services import block_store, events, ip_quota, metrics, write_pause
from app.services import star_systems as ss
from app.services.blocklist_store import BlocklistStore
from app.services.lifecycle import migrate_promoted, star_to_post
from app.services.moderation import Moderator, get_moderator
from app.services.rate_limit import Rule, enforce
from app.services.redis_service import RedisService, brightness
from app.services.star_store import StarStore

router = APIRouter(prefix="/api/v1", tags=["systems"])
settings = get_settings()

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
STAR_NOT_FOUND = "별을 찾을 수 없어요. 이미 사라졌을 수 있어요."
REPLY_NOT_FOUND = "이야기를 찾을 수 없어요."
BLINDED_STAR = "가려진 별에는 이야기를 이을 수 없어요."
OWN_REPLY = "내가 쓴 이야기에는 공감할 수 없어요."
NETWORK_REPLY_RECOMMEND = (
    "같은 네트워크에서 이 이야기에 공감한 사람이 많아서 이번 공감은 반영하지 않았어요."
)
NETWORK_REPLY_REPORT = (
    "같은 네트워크에서 이 이야기를 신고한 사람이 많아서 이번 신고는 반영하지 않았어요."
)
FULL_STAR = "이 별에는 이야기가 가득 찼어요."
NOT_KEEPER = (
    "이 행성계의 별지기만 할 수 있어요. 별을 띄운 사람과, 공감을 가장 많이 받은 이야기를 "
    "쓴 사람이 별지기예요."
)


def _http(code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _star_state(star_id: str, planets: int, ttl: int, score: int, status_value: str) -> dict:
    permanent = status_value == PostStatus.PERMANENT.value
    ttl_seconds = 0 if permanent else max(0, ttl)
    return {
        "id": star_id,
        "planets": planets,
        "is_system": ss.is_system(planets),
        "ttl_seconds": ttl_seconds,
        "expires_at": None
        if permanent
        else (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).isoformat(),
        "score": score,
        "brightness": brightness(score, status_value),
        "status": status_value,
    }


async def _publish_star_state(redis_client: redis.Redis, state: dict) -> None:
    data = {k: v for k, v in state.items() if k != "is_system"}
    if data["status"] == PostStatus.PERMANENT.value:
        data = {"id": data["id"], "planets": data["planets"]}
    await events.publish(redis_client, events.STAR_UPDATED, data)


async def _publish_permanent(
    redis_client: redis.Redis, store: StarStore, star_id: str
) -> None:
    star = await store.get_star(star_id)
    if star:
        await events.publish(redis_client, events.STAR_PERMANENT, star_to_post(star))


@router.get(
    "/posts/{post_id}/replies",
    response_model=ReplyListResponse,
    responses={404: {"description": "별이 없음"}},
)
async def list_replies(
    post_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: Optional[str] = Depends(optional_anon),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """별에 이어 쓴 이야기(행성) 목록 (쓴 순서). 가려진 별이면 이야기도 보여 주지 않습니다."""
    redis_service = RedisService(redis_client)
    post = await redis_service.get_post(post_id)
    if post is not None and post["status"] != PostStatus.PERMANENT.value:
        replies = await ss.list_live_replies(redis_client, post_id)
        status_value = post["status"]
    else:
        if post is not None:  # 승격됐지만 아직 옮기지 못한 별
            await migrate_promoted(redis_service, store, [post_id])
        star = await store.get_star(post_id)
        if star is None:
            raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
        replies = await store.list_replies(post_id)
        status_value = star.get("status", PostStatus.PERMANENT.value)
    if status_value == PostStatus.BLINDED.value:
        replies = []
    # 행성계인지는 모두에게 같게, 보이는 이야기에서는 내가 숨긴 것을 뺍니다.
    planets = len(replies)
    replies = block_store.drop_hidden(
        replies, await block_store.hidden_items(redis_client, anon_id)
    )
    return ReplyListResponse(
        star_id=post_id,
        replies=[ReplyResponse(**ss.to_reply_response(r)) for r in replies],
        total=len(replies),
        is_system=ss.is_system(planets),
        system_min_planets=settings.system_min_planets,
    )


async def _moderate(
    content: str,
    moderator: Moderator,
    blocklist_store: BlocklistStore,
    redis_client: redis.Redis,
):
    verdict = await moderator.check(
        content, blocklist_store=blocklist_store, redis_client=redis_client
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
    return verdict


@router.post(
    "/posts/{post_id}/replies",
    response_model=ReplyCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ContentRejectedResponse, "description": "모더레이션으로 거절됨"},
        403: {"description": "쓰기가 잠시 멈춰 있음 (detail.code가 WRITING_PAUSED)"},
        404: {"description": "별이 없음 (사라졌을 수 있음)"},
        409: {"description": "가려진 별이거나 이야기가 가득 참"},
        503: {"model": ContentRejectedResponse, "description": "모더레이션을 할 수 없어 거절됨"},
    },
)
async def create_reply(
    body: ReplyCreate,
    post_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
    moderator: Moderator = Depends(get_moderator),
    blocklist_store: BlocklistStore = Depends(get_blocklist_store),
):
    """
    별에 이야기(행성)를 이어 씁니다. 별과 같은 모더레이션을 거칩니다.
    이야기를 쓰면 부모 별의 수명이 늘고(한 사람이 별 하나에 한 번), 이야기가 기준 수 이상
    모이면 행성계가 됩니다. 자해·자살 관련 글은 막지 않고 응답의 support에 도움 안내를 싣습니다.
    """
    await enforce(
        redis_client,
        Rule("reply:m", anon_id, settings.rate_limit_reply_per_minute, 60),
        Rule("reply:h", anon_id, settings.rate_limit_reply_per_hour, 3600),
        Rule("reply:ip", ip_hash, settings.rate_limit_reply_ip_per_minute, 60),
    )
    await write_pause.ensure_can_write(redis_client, my_ids)
    verdict = await _moderate(body.content, moderator, blocklist_store, redis_client)

    reply = ss.reply_record(post_id, body.content, anon_id)
    redis_service = RedisService(redis_client)
    # 이야기는 누구나 이을 수 있지만, 한 네트워크가 별을 밝힐 수 있는 횟수에는 상한이 있습니다.
    room = await ip_quota.take(redis_client, "reply", post_id, ip_hash)
    result = await ss.create_reply(redis_client, reply, give_points=room)
    if room and not result.awarded:
        await ip_quota.give_back(redis_client, "reply", post_id, ip_hash)
    reply_status = "active"

    if result.code == ss.BLINDED:
        raise _http(status.HTTP_409_CONFLICT, BLINDED_STAR)
    if result.code == ss.FULL:
        raise _http(status.HTTP_409_CONFLICT, FULL_STAR)

    if result.code == ss.OK:
        status_value = (
            PostStatus.PERMANENT.value if result.promoted else PostStatus.ACTIVE.value
        )
        state = _star_state(post_id, result.planets, result.ttl, result.score, status_value)
        if result.promoted:
            await migrate_promoted(redis_service, store, [post_id])
            await _publish_permanent(redis_client, store, post_id)
            reply_status = "permanent"
        else:
            await _publish_star_state(redis_client, state)
    else:
        # 영원히 남는 별 (옮기는 중이면 먼저 옮깁니다)
        if result.code == ss.PENDING_PERMANENT:
            await migrate_promoted(redis_service, store, [post_id])
        added = await store.add_reply(reply, settings.reply_max_per_star)
        if not added.found:
            star = await store.get_star(post_id)
            if star is not None:
                raise _http(status.HTTP_409_CONFLICT, BLINDED_STAR)
            raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
        if added.full:
            raise _http(status.HTTP_409_CONFLICT, FULL_STAR)
        star = await store.get_star(post_id)
        score = int(star.get("score", 0)) if star else 0
        state = _star_state(post_id, added.planets, 0, score, PostStatus.PERMANENT.value)
        reply_status = "permanent"
        await _publish_star_state(redis_client, state)

    reply_out = ReplyResponse(
        **ss.to_reply_response({**reply, "recommendations": 0, "reports": 0, "status": reply_status})
    )
    await events.publish(redis_client, events.REPLY_BORN, reply_out.model_dump(mode="json"))
    await metrics.record(redis_client, "replies", anon_id)
    became_system = state["planets"] == max(1, settings.system_min_planets)
    if became_system:
        logger.info(f"행성계가 됨: {post_id}")
    support = (
        SupportNotice(message=verdict.support.message, phone=verdict.support.phone)
        if verdict.support
        else None
    )
    return ReplyCreateResponse(
        reply=reply_out,
        star=StarAfterReply(**state),
        became_system=became_system,
        support=support,
    )


async def _not_counted(
    redis_client: redis.Redis, store: StarStore, post_id: str, reply_id: str, message: str
) -> ReplyReactResponse:
    """반응을 반영하지 않을 때 돌려줄 이야기의 지금 상태. 없으면 404입니다."""
    _, replies = await ss.star_author(redis_client, store, post_id)
    reply = next((r for r in replies if r["id"] == reply_id), None)
    if reply is None:
        raise _http(status.HTTP_404_NOT_FOUND, REPLY_NOT_FOUND)
    return ReplyReactResponse(
        success=False,
        recommendations=int(reply.get("recommendations") or 0),
        reports=int(reply.get("reports") or 0),
        status=reply.get("status") or "active",
        message=message,
    )


async def _react(
    kind: Literal["recommend", "report"],
    post_id: str,
    reply_id: str,
    anon_id: str,
    ip_hash: str,
    redis_client: redis.Redis,
    store: StarStore,
) -> ReplyReactResponse:
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    redis_service = RedisService(redis_client)
    if not await ip_quota.take(redis_client, kind, reply_id, ip_hash):
        message = NETWORK_REPLY_RECOMMEND if kind == "recommend" else NETWORK_REPLY_REPORT
        return await _not_counted(redis_client, store, post_id, reply_id, message)
    room = kind == "recommend" and await ip_quota.take(
        redis_client, "reply-like", post_id, ip_hash
    )
    result = await ss.react_reply(
        redis_client, post_id, reply_id, anon_id, kind, give_points=room
    )
    if room and not result.awarded:
        await ip_quota.give_back(redis_client, "reply-like", post_id, ip_hash)
    if result.code in (ss.DUPLICATE, ss.BLINDED):
        await ip_quota.give_back(redis_client, kind, reply_id, ip_hash)

    if result.code in (ss.OK, ss.DUPLICATE, ss.BLINDED):
        duplicate = result.code == ss.DUPLICATE
        if result.code == ss.OK:
            if result.newly_blinded:
                await events.publish(
                    redis_client, events.REPLY_BLINDED, {"id": reply_id, "star_id": post_id}
                )
            if kind == "recommend":
                if result.promoted:
                    await migrate_promoted(redis_service, store, [post_id])
                    await _publish_permanent(redis_client, store, post_id)
                else:
                    post = await redis_service.get_post(post_id)
                    if post:
                        await events.publish(
                            redis_client,
                            events.STAR_UPDATED,
                            {
                                "id": post_id,
                                "score": post["score"],
                                "brightness": post["brightness"],
                                "ttl_seconds": post["ttl_seconds"],
                                "expires_at": post["expires_at"],
                            },
                        )
            await metrics.record(
                redis_client, "recommends" if kind == "recommend" else "reports", anon_id
            )
        message = None
        if result.code == ss.BLINDED:
            message = "가려진 이야기에는 공감할 수 없어요."
        elif duplicate:
            message = "이미 공감한 이야기예요." if kind == "recommend" else "이미 신고한 이야기예요."
        elif result.newly_blinded:
            message = "신고가 많이 모여 이야기가 가려졌어요."
        status_value = "permanent" if result.promoted and result.status != "blinded" else result.status
        return ReplyReactResponse(
            success=result.code == ss.OK,
            duplicate=duplicate,
            recommendations=result.recommendations,
            reports=result.reports,
            status=status_value or "active",
            message=message,
        )

    if result.code == ss.PENDING_PERMANENT:
        await migrate_promoted(redis_service, store, [post_id])
    elif result.code == ss.NOT_FOUND and await redis_service.get_post(post_id):
        await ip_quota.give_back(redis_client, kind, reply_id, ip_hash)
        raise _http(status.HTTP_404_NOT_FOUND, REPLY_NOT_FOUND)

    stored = await store.react_reply(
        post_id, reply_id, anon_id, kind, settings.report_blind_threshold
    )
    if not stored.found or stored.duplicate or (
        stored.status == "blinded" and kind == "recommend"
    ):
        await ip_quota.give_back(redis_client, kind, reply_id, ip_hash)
    if not stored.found:
        raise _http(status.HTTP_404_NOT_FOUND, REPLY_NOT_FOUND)
    if not stored.duplicate and not (stored.status == "blinded" and kind == "recommend"):
        await metrics.record(
            redis_client, "recommends" if kind == "recommend" else "reports", anon_id
        )
    if stored.newly_blinded:
        await events.publish(
            redis_client, events.REPLY_BLINDED, {"id": reply_id, "star_id": post_id}
        )
    blocked = stored.status == "blinded" and kind == "recommend"
    message = None
    if blocked:
        message = "가려진 이야기에는 공감할 수 없어요."
    elif stored.duplicate:
        message = "이미 공감한 이야기예요." if kind == "recommend" else "이미 신고한 이야기예요."
    elif stored.newly_blinded:
        message = "신고가 많이 모여 이야기가 가려졌어요."
    return ReplyReactResponse(
        success=not stored.duplicate and not blocked,
        duplicate=stored.duplicate,
        recommendations=stored.recommendations,
        reports=stored.reports,
        status=stored.status,
        message=message,
    )


@router.post(
    "/posts/{post_id}/replies/{reply_id}/recommend",
    response_model=ReplyReactResponse,
    responses={404: {"description": "별이나 이야기가 없음"}},
)
async def recommend_reply(
    post_id: str = Path(..., pattern=ID_PATTERN),
    reply_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이야기에 공감합니다. 처음 공감한 이야기는 부모 별을 조금 밝힙니다(별 하나에 한 번)."""
    # 공감을 많이 받은 이야기를 쓴 사람은 별지기가 되므로, 자기 이야기 공감은 세지 않습니다.
    _, replies = await ss.star_author(redis_client, store, post_id)
    if any(r["id"] == reply_id and r.get("author_id") in my_ids for r in replies):
        return await _not_counted(redis_client, store, post_id, reply_id, OWN_REPLY)
    return await _react("recommend", post_id, reply_id, anon_id, ip_hash, redis_client, store)


@router.post(
    "/posts/{post_id}/replies/{reply_id}/report",
    response_model=ReplyReactResponse,
    responses={404: {"description": "별이나 이야기가 없음"}},
)
async def report_reply(
    post_id: str = Path(..., pattern=ID_PATTERN),
    reply_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이야기를 신고합니다. 신고가 기준 수에 닿으면 이야기가 가려집니다."""
    return await _react("report", post_id, reply_id, anon_id, ip_hash, redis_client, store)


async def _usable_system(
    redis_service: RedisService, store: StarStore, star_id: str
) -> dict:
    """잇기에 쓸 수 있는 행성계인지 봅니다. 아니면 404·409를 냅니다."""
    star = await ss.find_star(redis_service, store, star_id)
    if star is None:
        raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
    if star["status"] == PostStatus.BLINDED.value:
        raise _http(status.HTTP_409_CONFLICT, "가려진 별은 이을 수 없어요.")
    if not ss.is_system(int(star.get("planets", 0))):
        raise _http(
            status.HTTP_409_CONFLICT,
            f"이야기가 {settings.system_min_planets}개 이상 모인 행성계끼리만 이을 수 있어요.",
        )
    return star


async def _require_keeper(
    redis_client: redis.Redis, store: StarStore, star_id: str, anon_ids: frozenset[str]
) -> None:
    if not await ss.is_keeper(redis_client, store, star_id, anon_ids):
        raise _http(status.HTTP_403_FORBIDDEN, NOT_KEEPER)


@router.get("/posts/{post_id}/links", response_model=LinkListResponse)
async def list_links(
    post_id: str = Path(..., pattern=ID_PATTERN),
    _: Optional[str] = Depends(optional_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    행성계 하나의 선. 토큰을 보낸 사람이 별지기이면 주고받은 잇기 요청도 함께 보여 줍니다.
    """
    redis_service = RedisService(redis_client)
    if await ss.find_star(redis_service, store, post_id) is None:
        raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
    keeper = await ss.is_keeper(redis_client, store, post_id, my_ids)
    items: list[LinkItem] = []
    for info in await ss.links_of(redis_client, post_id):
        if info.state != "linked" and not keeper:
            continue
        other = await ss.find_star(redis_service, store, info.other)
        if other is None or other["status"] == PostStatus.BLINDED.value:
            continue
        items.append(LinkItem(star=PostResponse(**other), state=info.state))
    return LinkListResponse(star_id=post_id, is_keeper=keeper, links=items)


@router.get("/posts/{post_id}/links/suggestions", response_model=LinkSuggestionResponse)
async def suggest_links(
    post_id: str = Path(..., pattern=ID_PATTERN),
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 행성계와 이어 볼 만한 행성계. 별과 이야기 글이 많이 겹치는 순서입니다."""
    await enforce(
        redis_client,
        Rule("suggest:ip", ip_hash, settings.rate_limit_suggest_ip_per_minute, 60),
    )
    if await ss.find_star(RedisService(redis_client), store, post_id) is None:
        raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
    found = await ss.suggest_links(redis_client, store, post_id)
    return LinkSuggestionResponse(
        star_id=post_id,
        suggestions=[
            LinkSuggestion(star=PostResponse(**item["star"]), similarity=item["similarity"])
            for item in found
        ],
    )


@router.post(
    "/posts/{post_id}/links",
    response_model=LinkResponse,
    responses={
        400: {"description": "같은 별끼리는 이을 수 없음"},
        403: {"description": "이 행성계의 별지기가 아님"},
        404: {"description": "별이 없음"},
        409: {"description": "행성계가 아니거나 가려졌거나 선이 너무 많음, 또는 이미 요청함"},
    },
)
async def request_link(
    body: LinkCreate,
    post_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    이 행성계의 별지기가 다른 행성계에 잇기를 요청합니다. 그쪽 별지기가 받아들이면 선이
    생깁니다. 그쪽에서 먼저 요청해 둔 상태면 바로 이어집니다.
    """
    target_id = body.target_id
    if target_id == post_id:
        raise _http(status.HTTP_400_BAD_REQUEST, "같은 별끼리는 이을 수 없어요.")
    if not is_valid_id(target_id):
        raise _http(status.HTTP_404_NOT_FOUND, STAR_NOT_FOUND)
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    redis_service = RedisService(redis_client)
    await _usable_system(redis_service, store, post_id)
    await _require_keeper(redis_client, store, post_id, my_ids)
    await _usable_system(redis_service, store, target_id)

    code = await ss.request_link(redis_client, post_id, target_id, anon_id)
    if code == ss.FULL:
        raise _http(status.HTTP_409_CONFLICT, "이 행성계에는 이어진 선과 요청이 너무 많아요.")
    if code == ss.ALREADY_REQUESTED:
        return LinkResponse(state="requested", message="이미 잇기를 요청해 둔 행성계예요.")
    if code == ss.DUPLICATE:
        return LinkResponse(state="linked", message="이미 이어진 행성계예요.")
    await metrics.record(redis_client, "links", anon_id)
    await events.publish(redis_client, events.COSMOS_UPDATED, {})
    if code == ss.OK:
        return LinkResponse(
            state="linked",
            newly_linked=True,
            message="저쪽에서도 잇기를 바라고 있었어요. 두 행성계가 이어졌어요.",
        )
    return LinkResponse(
        state="requested",
        message="잇기를 요청했어요. 저쪽 별지기가 받아들이면 선이 생겨요.",
    )


@router.post(
    "/posts/{post_id}/links/{other_id}/accept",
    response_model=LinkResponse,
    responses={403: {"description": "별지기가 아님"}, 404: {"description": "받은 요청이 없음"}},
)
async def accept_link(
    post_id: str = Path(..., pattern=ID_PATTERN),
    other_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 행성계의 별지기가 다른 행성계에서 온 잇기 요청을 받아들입니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    redis_service = RedisService(redis_client)
    await _usable_system(redis_service, store, post_id)
    await _require_keeper(redis_client, store, post_id, my_ids)
    await _usable_system(redis_service, store, other_id)
    code = await ss.accept_link(redis_client, post_id, other_id, anon_id)
    if code == ss.DUPLICATE:
        return LinkResponse(state="linked", message="이미 이어진 행성계예요.")
    if code != ss.OK:
        raise _http(status.HTTP_404_NOT_FOUND, "받은 잇기 요청이 없어요.")
    await metrics.record(redis_client, "links", anon_id)
    await events.publish(redis_client, events.COSMOS_UPDATED, {})
    return LinkResponse(state="linked", newly_linked=True, message="두 행성계가 이어졌어요.")


@router.delete(
    "/posts/{post_id}/links/{other_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={403: {"description": "별지기가 아님"}, 404: {"description": "선이나 요청이 없음"}},
)
async def remove_link(
    post_id: str = Path(..., pattern=ID_PATTERN),
    other_id: str = Path(..., pattern=ID_PATTERN),
    anon_id: str = Depends(require_anon),
    my_ids: frozenset[str] = Depends(my_anon_ids),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 행성계의 별지기가 요청을 거절·취소하거나 이어진 선을 끊습니다."""
    await enforce(
        redis_client,
        Rule("react", anon_id, settings.rate_limit_reaction_per_minute, 60),
    )
    await _require_keeper(redis_client, store, post_id, my_ids)
    removed = await ss.remove_link(redis_client, post_id, other_id)
    if removed is None:
        raise _http(status.HTTP_404_NOT_FOUND, "두 행성계 사이에 선이나 요청이 없어요.")
    if removed == "linked":
        await events.publish(redis_client, events.COSMOS_UPDATED, {})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/cosmos", response_model=CosmosResponse)
async def get_cosmos(
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """우주 전체의 선(행성계 사이)과 은하. 토큰 없이 읽습니다."""
    try:
        return CosmosResponse(**await ss.cosmos(redis_client, store))
    except Exception:
        logger.exception("우주 지도 계산 실패")
        raise _http(status.HTTP_500_INTERNAL_SERVER_ERROR, "우주 지도를 불러오지 못했습니다.")
