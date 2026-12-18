"""
관리자 API (금칙어 관리)

- POST /api/v1/admin/session: 관리자 비밀번호로 로그인해 세션 토큰을 받습니다.
- 금칙어 목록·추가·수정·삭제와 변경 이력은 관리자 세션 토큰이 필요합니다.

금칙어가 바뀌면 Redis의 버전 값을 올려 모든 API 프로세스가 다음 글부터 새 목록으로
검사합니다.
"""

from datetime import datetime, timezone
from typing import Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from loguru import logger

from app.api.deps import client_ip_hash, get_blocklist_store, require_admin
from app.core.admin import AdminSession, admin_enabled, check_password, issue_admin_token
from app.core.config import get_redis, get_settings
from app.schemas.admin import (
    AdminLoginRequest,
    AdminSessionInfo,
    AdminSessionResponse,
    BlockedWord,
    BlockedWordCreate,
    BlockedWordEventListResponse,
    BlockedWordListResponse,
    BlockedWordUpdate,
)
from app.services.blocklist_store import BlocklistStore, DuplicateWordError
from app.services.moderation import Moderator, bump_blocklist_version, get_moderator, normalize
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
settings = get_settings()

MIN_NORMALIZED_LENGTH = 2
NOT_FOUND_DETAIL = "금칙어를 찾을 수 없어요."
DUPLICATE_DETAIL = "같은 금칙어가 이미 있어요. (띄어쓰기·기호·대소문자는 같은 것으로 봐요)"


def _normalized_or_422(word: str) -> str:
    normalized = normalize(word)
    if len(normalized) < MIN_NORMALIZED_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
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
