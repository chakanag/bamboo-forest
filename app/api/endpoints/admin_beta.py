"""
관리자 API: 클로즈드 베타 (초대 코드, 의견, 베타 지표)

- 초대 코드: 목록·만들기·수정(켜기/끄기, 사용 한도, 만료일, 메모). 코드를 끄면 그 코드로는
  새로 들어올 수 없지만, 이미 받은 익명 토큰은 그대로 쓸 수 있습니다.
- 의견: 목록(새 의견 먼저 거르기), 처리 완료 표시, 지우기
- 베타 지표: 최근 며칠의 익명 사용 통계와 최근 서버 오류
"""

from typing import Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from loguru import logger

from app.api.deps import get_beta_store, require_admin
from app.core.admin import AdminSession
from app.core.config import get_redis
from app.schemas.beta import (
    Feedback,
    FeedbackList,
    FeedbackStatus,
    FeedbackUpdate,
    Invite,
    InviteCreate,
    InviteList,
    InviteUpdate,
    MetricsSummary,
)
from app.services import metrics
from app.services.beta_store import DuplicateCodeError, SqliteBetaStore, normalize_code

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

MIN_CODE_LENGTH = 4
INVITE_NOT_FOUND = "초대 코드를 찾을 수 없어요."
FEEDBACK_NOT_FOUND = "의견을 찾을 수 없어요."


@router.get("/invites", response_model=InviteList)
async def list_invites(
    _: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """초대 코드 목록 (최근에 만든 것부터)"""
    return InviteList(invites=await store.list_invites())


@router.post(
    "/invites",
    response_model=Invite,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "같은 코드가 이미 있음"}},
)
async def create_invite(
    body: InviteCreate,
    admin: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """초대 코드 만들기. 코드를 비워 두면 8자리 코드를 만들어 줍니다."""
    code: Optional[str] = None
    if body.code and body.code.strip():
        code = normalize_code(body.code)
        if len(code) < MIN_CODE_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"초대 코드는 글자·숫자 {MIN_CODE_LENGTH}자 이상이어야 해요.",
            )
    try:
        record = await store.create_invite(
            code, body.note.strip(), body.max_uses, body.expires_at, admin.name
        )
    except DuplicateCodeError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="같은 초대 코드가 이미 있어요.")
    logger.info(f"초대 코드 추가 #{record['id']} ({admin.name})")
    return record


@router.patch("/invites/{invite_id}", response_model=Invite, responses={404: {"description": "없음"}})
async def update_invite(
    invite_id: int,
    body: InviteUpdate,
    admin: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """초대 코드 수정. 보낸 필드만 바꿉니다."""
    changes = body.model_dump(exclude_none=True, exclude={"clear_expires_at"})
    if body.clear_expires_at:
        changes["expires_at"] = None
    if "note" in changes:
        changes["note"] = changes["note"].strip()
    record = await store.update_invite(invite_id, changes)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=INVITE_NOT_FOUND)
    logger.info(f"초대 코드 수정 #{invite_id} ({admin.name})")
    return record


@router.get("/feedback", response_model=FeedbackList)
async def list_feedback(
    status_filter: Optional[FeedbackStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    _: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """의견 목록 (최신 먼저)"""
    items, total = await store.list_feedback(status_filter, page, per_page)
    return FeedbackList(items=items, total=total, page=page, per_page=per_page)


@router.patch("/feedback/{feedback_id}", response_model=Feedback, responses={404: {"description": "없음"}})
async def update_feedback(
    feedback_id: int,
    body: FeedbackUpdate,
    _: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """처리 완료(done) 또는 새 의견(new)으로 표시"""
    record = await store.set_feedback_status(feedback_id, body.status)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=FEEDBACK_NOT_FOUND)
    return record


@router.delete(
    "/feedback/{feedback_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "없음"}},
)
async def delete_feedback(
    feedback_id: int,
    admin: AdminSession = Depends(require_admin),
    store: SqliteBetaStore = Depends(get_beta_store),
):
    """의견 지우기 (되돌릴 수 없음)"""
    if not await store.delete_feedback(feedback_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=FEEDBACK_NOT_FOUND)
    logger.info(f"의견 삭제 #{feedback_id} ({admin.name})")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/metrics", response_model=MetricsSummary)
async def get_metrics(
    days: int = Query(14, ge=1, le=90),
    _: AdminSession = Depends(require_admin),
    redis_client: redis.Redis = Depends(get_redis),
):
    """베타 지표: 하루별 익명 사용 통계(한국 시간 기준, 최신 날짜 먼저)와 최근 서버 오류"""
    return await metrics.summary(redis_client, days)
