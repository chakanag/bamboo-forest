"""
관리자 API (금칙어 관리, 별 삭제)

- POST /api/v1/admin/session: 관리자 비밀번호로 로그인해 세션 토큰을 받습니다.
- 금칙어 목록·추가·수정·삭제와 변경 이력은 관리자 세션 토큰이 필요합니다.
- GET /api/v1/admin/stars/{id}/replies, DELETE /api/v1/admin/stars/{id}/replies/{reply_id}:
  별에 이어 쓴 이야기(행성)를 확인하고 하나씩 지웁니다. 가려진 이야기도 본문을 보여 줍니다.
- GET/DELETE /api/v1/admin/stars/{id}: 별 하나를 확인하고 지웁니다. 개인정보가 담긴 글,
  권리 침해 신고, 불법 정보처럼 신고 수를 기다릴 수 없을 때 씁니다. 살아 있는 별과
  영원히 남는 별 모두 본문과 반응 기록까지 지웁니다(되돌릴 수 없음).

- POST /api/v1/admin/stars/{id}/pause-author (이야기는 .../replies/{reply_id}/pause-author):
  이 글을 쓴 사람이 정한 날까지 새 글을 쓰지 못하게 합니다. 올라온 글은 그대로 둡니다.
- GET /api/v1/admin/pauses, DELETE /api/v1/admin/pauses/{id}: 걸려 있는 멈춤 보기와 풀기.

금칙어가 바뀌면 Redis의 버전 값을 올려 모든 API 프로세스가 다음 글부터 새 목록으로
검사합니다.
"""

from datetime import datetime, timezone
from typing import Literal, Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from loguru import logger

from app.api.deps import client_ip_hash, get_blocklist_store, get_star_store, require_admin
from app.core.admin import AdminSession, admin_enabled, check_password, issue_admin_token
from app.core.config import get_redis, get_settings
from app.schemas.admin import (
    AdminLoginRequest,
    AdminSessionInfo,
    AdminSessionResponse,
    AdminStar,
    AdminStarListResponse,
    AuthorPause,
    AuthorPauseCreate,
    BlockedWord,
    BlockedWordCreate,
    BlockedWordEventListResponse,
    BlockedWordListResponse,
    BlockedWordUpdate,
)
from app.schemas.system import AdminReply
from app.services import events
from app.services import star_systems
from app.services import write_pause
from app.services.blocklist_store import BlocklistStore, DuplicateWordError
from app.services.moderation import Moderator, bump_blocklist_version, get_moderator, normalize
from app.services.rate_limit import Rule, enforce
from app.services.redis_service import RedisService
from app.services.star_store import StarStore

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
settings = get_settings()

MIN_NORMALIZED_LENGTH = 2
NOT_FOUND_DETAIL = "금칙어를 찾을 수 없어요."
STAR_NOT_FOUND_DETAIL = "별을 찾을 수 없어요. 이미 사라졌거나 지워졌을 수 있어요."
STAR_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
DUPLICATE_DETAIL = "같은 금칙어가 이미 있어요. (띄어쓰기·기호·대소문자는 같은 것으로 봐요)"


def _normalized_or_422(word: str) -> str:
    normalized = normalize(word)
    if len(normalized) < MIN_NORMALIZED_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "금칙어는 기호를 빼고 두 글자 이상이어야 해요. "
                "한 글자는 너무 많은 글을 막아서 받지 않아요."
            ),
        )
    return normalized


async def _changed(redis_client: redis.Redis, moderator: Moderator) -> None:
    moderator.blocklist.invalidate()
    try:
        await bump_blocklist_version(redis_client)
    except Exception as e:
        # 다른 프로세스는 늦어도 MODERATION_BLOCKLIST_REFRESH_SECONDS 안에 다시 읽습니다.
        logger.warning(f"금칙어 버전을 올리지 못했습니다: {type(e).__name__}")


@router.post(
    "/session",
    response_model=AdminSessionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "비밀번호가 맞지 않음"},
        503: {"description": "관리자 기능이 꺼져 있음 (ADMIN_PASSWORD 없음)"},
    },
)
async def create_admin_session(
    body: AdminLoginRequest,
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
):
    """관리자 로그인. 받은 토큰을 Authorization: Bearer 헤더로 보내세요."""
    if not admin_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="관리자 기능이 꺼져 있어요. 서버에 ADMIN_PASSWORD를 설정해 주세요.",
        )
    await enforce(
        redis_client,
        Rule("admin-login", ip_hash, settings.rate_limit_admin_login_per_hour, 3600),
    )
    if not check_password(body.password):
        logger.warning("관리자 로그인 실패")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="비밀번호가 맞지 않아요.",
        )
    token, expires_at = issue_admin_token(body.name)
    logger.info(f"관리자 로그인: {body.name}")
    return AdminSessionResponse(
        token=token,
        name=body.name,
        expires_at=datetime.fromtimestamp(expires_at, tz=timezone.utc),
    )


@router.get("/session", response_model=AdminSessionInfo)
async def get_admin_session(admin: AdminSession = Depends(require_admin)):
    """지금 세션 확인"""
    return AdminSessionInfo(
        name=admin.name,
        expires_at=datetime.fromtimestamp(admin.expires_at, tz=timezone.utc),
    )


@router.get("/blocked-words", response_model=BlockedWordListResponse)
async def list_blocked_words(
    q: Optional[str] = Query(None, max_length=100, description="표현으로 찾기"),
    active: Optional[bool] = Query(None, description="켜짐/꺼짐으로 거르기"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    _: AdminSession = Depends(require_admin),
    store: BlocklistStore = Depends(get_blocklist_store),
):
    """금칙어 목록 (최근에 추가한 것부터)"""
    words, total = await store.list_words(q.strip() if q else None, active, page, per_page)
    return BlockedWordListResponse(words=words, total=total, page=page, per_page=per_page)


@router.post(
    "/blocked-words",
    response_model=BlockedWord,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "같은 금칙어가 이미 있음"}},
)
async def create_blocked_word(
    body: BlockedWordCreate,
    admin: AdminSession = Depends(require_admin),
    store: BlocklistStore = Depends(get_blocklist_store),
    redis_client: redis.Redis = Depends(get_redis),
    moderator: Moderator = Depends(get_moderator),
):
    """금칙어 추가"""
    normalized = _normalized_or_422(body.word)
    try:
        record = await store.create_word(body.word, normalized, body.note, body.active, admin.name)
    except DuplicateWordError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DUPLICATE_DETAIL)
    await _changed(redis_client, moderator)
    logger.info(f"금칙어 추가 #{record['id']} ({admin.name})")
    return record


@router.patch(
    "/blocked-words/{word_id}",
    response_model=BlockedWord,
    responses={404: {"description": "없음"}, 409: {"description": "같은 금칙어가 이미 있음"}},
)
async def update_blocked_word(
    word_id: int,
    body: BlockedWordUpdate,
    admin: AdminSession = Depends(require_admin),
    store: BlocklistStore = Depends(get_blocklist_store),
    redis_client: redis.Redis = Depends(get_redis),
    moderator: Moderator = Depends(get_moderator),
):
    """금칙어 수정·켜기·끄기. 보낸 필드만 바꿉니다."""
    changes = body.model_dump(exclude_none=True)
    if "word" in changes:
        changes["normalized"] = _normalized_or_422(changes["word"])
    try:
        record = await store.update_word(word_id, changes, admin.name)
    except DuplicateWordError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DUPLICATE_DETAIL)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    if changes:
        await _changed(redis_client, moderator)
        logger.info(f"금칙어 수정 #{word_id} ({admin.name})")
    return record


@router.delete(
    "/blocked-words/{word_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "없음"}},
)
async def delete_blocked_word(
    word_id: int,
    admin: AdminSession = Depends(require_admin),
    store: BlocklistStore = Depends(get_blocklist_store),
    redis_client: redis.Redis = Depends(get_redis),
    moderator: Moderator = Depends(get_moderator),
):
    """금칙어 삭제 (이력은 남습니다)"""
    if not await store.delete_word(word_id, admin.name):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    await _changed(redis_client, moderator)
    logger.info(f"금칙어 삭제 #{word_id} ({admin.name})")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/blocked-words/history", response_model=BlockedWordEventListResponse)
async def list_blocked_word_history(
    word_id: Optional[int] = Query(None, description="한 금칙어의 이력만"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    _: AdminSession = Depends(require_admin),
    store: BlocklistStore = Depends(get_blocklist_store),
):
    """금칙어 변경 이력 (최신 먼저)"""
    events, total = await store.list_events(word_id, page, per_page)
    return BlockedWordEventListResponse(events=events, total=total, page=page, per_page=per_page)


def _permanent_admin_star(star: dict) -> AdminStar:
    return AdminStar(
        id=star["id"],
        content=star.get("content", ""),
        created_at=star["created_at"],
        status=star.get("status", "permanent"),
        location="permanent",
        views=int(star.get("views", 0)),
        recommendations=int(star.get("recommendations", 0)),
        reports=int(star.get("reports", 0)),
        score=int(star.get("score", 0)),
    )


@router.get("/stars", response_model=AdminStarListResponse)
async def list_stars_for_admin(
    where: Literal["live", "permanent"] = Query("live", description="live: 살아 있는 별, permanent: 영원히 남는 별"),
    q: Optional[str] = Query(None, max_length=100, description="본문에 들어 있는 글자로 찾기"),
    reported: bool = Query(False, description="신고가 1건 이상인 별만"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    _: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """
    관리자용 별 목록 (최신순). ID를 몰라도 본문이나 신고 여부로 찾아 지울 수 있게 합니다.
    블라인드된 별도 본문을 보여 주고, 조회수는 오르지 않습니다.
    """
    query = q.strip() if q and q.strip() else None
    if where == "live":
        posts, total = await RedisService(redis_client).list_live_for_admin(
            page, per_page, query, reported
        )
        stars = [AdminStar(**post, location="live") for post in posts]
    else:
        records, total = await store.list_for_admin(page, per_page, query, reported)
        stars = [_permanent_admin_star(r) for r in records]
    return AdminStarListResponse(stars=stars, total=total, page=page, per_page=per_page)


@router.get(
    "/stars/{post_id}",
    response_model=AdminStar,
    responses={404: {"description": "없음 (사라졌거나 지워짐)"}},
)
async def get_star_for_admin(
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    _: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """별 하나 확인 (블라인드된 별도 본문을 보여 줍니다. 조회수는 오르지 않습니다)"""
    post = await RedisService(redis_client).get_post_raw(post_id)
    if post is not None:
        return AdminStar(**post, location="live")
    star = await store.get_star(post_id)
    if star is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=STAR_NOT_FOUND_DETAIL)
    return _permanent_admin_star(star)


@router.delete(
    "/stars/{post_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "없음 (사라졌거나 이미 지워짐)"}},
)
async def delete_star(
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    admin: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """별 지우기. 살아 있는 별과 영원히 남는 별 모두 본문과 반응 기록까지 지웁니다."""
    removed_live = await RedisService(redis_client).remove_post(post_id)
    removed_permanent = await store.delete_star(post_id)
    if not (removed_live or removed_permanent):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=STAR_NOT_FOUND_DETAIL)
    await events.publish(redis_client, events.STAR_FADED, {"id": post_id})
    if await star_systems.remove_links_of(redis_client, post_id):
        await events.publish(redis_client, events.COSMOS_UPDATED, {})
    logger.info(f"관리자 별 삭제 {post_id} ({admin.name})")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


REPLY_NOT_FOUND_DETAIL = "이야기를 찾을 수 없어요. 이미 사라졌거나 지워졌을 수 있어요."


@router.get(
    "/stars/{post_id}/replies",
    response_model=list[AdminReply],
    responses={404: {"description": "별이 없음"}},
)
async def list_replies_for_admin(
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    _: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """별에 이어 쓴 이야기 (가려진 이야기도 본문을 보여 줍니다)"""
    post = await RedisService(redis_client).get_post(post_id)
    if post is not None and post["status"] != "permanent":
        replies = await star_systems.list_live_replies(redis_client, post_id)
        location = "live"
    else:
        if await store.get_star(post_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=STAR_NOT_FOUND_DETAIL
            )
        replies = await store.list_replies(post_id)
        location = "permanent"
    return [
        AdminReply(
            id=r["id"],
            star_id=post_id,
            content=r.get("content", ""),
            created_at=r["created_at"],
            recommendations=int(r.get("recommendations") or 0),
            reports=int(r.get("reports") or 0),
            status=r.get("status") or "active",
            location=location,
        )
        for r in replies
    ]


@router.delete(
    "/stars/{post_id}/replies/{reply_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "없음 (사라졌거나 이미 지워짐)"}},
)
async def delete_reply(
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    reply_id: str = Path(..., pattern=STAR_ID_PATTERN),
    admin: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이야기 하나 지우기 (되돌릴 수 없음). 부모 별의 이야기 수도 줄어듭니다."""
    removed = await star_systems.delete_live_reply(redis_client, post_id, reply_id)
    if not removed:
        removed = await store.delete_reply(post_id, reply_id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=REPLY_NOT_FOUND_DETAIL)
    await events.publish(
        redis_client, events.REPLY_BLINDED, {"id": reply_id, "star_id": post_id}
    )
    star = await star_systems.find_star(RedisService(redis_client), store, post_id)
    if star is not None:
        await events.publish(
            redis_client, events.STAR_UPDATED, {"id": post_id, "planets": star["planets"]}
        )
        if not star_systems.is_system(int(star["planets"])):
            await events.publish(redis_client, events.COSMOS_UPDATED, {})
    logger.info(f"관리자 이야기 삭제 {post_id}/{reply_id} ({admin.name})")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


NO_AUTHOR_DETAIL = "작성자 기록이 없는 글이에요. 탈퇴한 사람이 남긴 글일 수 있어요."
_PAUSE_RESPONSES = {
    404: {"description": "글이 없음 (사라졌거나 지워짐)"},
    409: {"description": "작성자 기록이 없음"},
}


async def _pause(
    redis_client: redis.Redis, author: Optional[str], body: AuthorPauseCreate, admin: AdminSession
) -> AuthorPause:
    if not author:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=NO_AUTHOR_DETAIL)
    record = await write_pause.create(redis_client, author, body.days, body.note, admin.name)
    logger.info(f"관리자 쓰기 멈춤 {record['id']} {body.days}일 ({admin.name})")
    return AuthorPause(**record)


@router.post(
    "/stars/{post_id}/pause-author",
    response_model=AuthorPause,
    status_code=status.HTTP_201_CREATED,
    responses=_PAUSE_RESPONSES,
)
async def pause_star_author(
    body: AuthorPauseCreate,
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    admin: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 별을 쓴 사람의 쓰기를 멈춥니다. 별은 그대로 둡니다."""
    author, _ = await star_systems.star_author(redis_client, store, post_id)
    if not author and await star_systems.find_star(RedisService(redis_client), store, post_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=STAR_NOT_FOUND_DETAIL)
    return await _pause(redis_client, author, body, admin)


@router.post(
    "/stars/{post_id}/replies/{reply_id}/pause-author",
    response_model=AuthorPause,
    status_code=status.HTTP_201_CREATED,
    responses=_PAUSE_RESPONSES,
)
async def pause_reply_author(
    body: AuthorPauseCreate,
    post_id: str = Path(..., pattern=STAR_ID_PATTERN),
    reply_id: str = Path(..., pattern=STAR_ID_PATTERN),
    admin: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
    store: StarStore = Depends(get_star_store),
):
    """이 이야기를 쓴 사람의 쓰기를 멈춥니다. 이야기는 그대로 둡니다."""
    _, replies = await star_systems.star_author(redis_client, store, post_id)
    reply = next((r for r in replies if r["id"] == reply_id), None)
    if reply is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=REPLY_NOT_FOUND_DETAIL)
    return await _pause(redis_client, reply.get("author_id"), body, admin)


@router.get("/pauses", response_model=list[AuthorPause])
async def list_pauses(
    _: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
):
    """걸려 있는 쓰기 멈춤 (기한이 가까운 것 먼저)"""
    return await write_pause.list_all(redis_client)


@router.delete(
    "/pauses/{pause_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "없음 (이미 풀렸거나 기한이 지남)"}},
)
async def lift_pause(
    pause_id: str = Path(..., pattern=STAR_ID_PATTERN),
    admin: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
):
    """쓰기 멈춤 풀기"""
    if not await write_pause.lift(redis_client, pause_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="이미 풀렸거나 기한이 지난 멈춤이에요."
        )
    logger.info(f"관리자 쓰기 멈춤 풀기 {pause_id} ({admin.name})")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
