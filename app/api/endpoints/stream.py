"""
실시간 별 이벤트 스트림 (SSE)

브라우저는 `new EventSource("/api/v1/stream")`로 구독합니다. 토큰은 필요 없습니다.
앱처럼 Authorization 헤더를 보낼 수 있으면 익명 토큰을 실어, 차단한 사람의 새 별을 받지 않을 수 있습니다.
이벤트 종류와 data 모양은 app/services/events.py에 적혀 있습니다.
"""

from typing import Callable, Optional

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.api.deps import client_ip_hash, get_star_store, optional_anon
from app.core.config import get_redis, get_settings
from app.services import block_store
from app.services import star_systems as ss
from app.services.events import (
    STAR_BORN,
    REPLY_BORN,
    STAR_PERMANENT,
    Event,
    EventHub,
    HubFull,
    get_event_hub,
    sse_stream,
)
from app.services.rate_limit import Rule, enforce
from app.services.star_store import StarStore

router = APIRouter(prefix="/api/v1", tags=["stream"])
settings = get_settings()


class _StarStream(StreamingResponse):
    """끝나면 꼭 구독을 푸는 스트림. 첫 글자를 보내기 전에 연결이 끊겨도 자리가 남지 않습니다."""

    def __init__(self, on_close: Callable[[], None], *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_close = on_close

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_close()


_EVENTS_DOC = (
    "Server-Sent Events. 이벤트: ready, star.born(별 전체), star.updated(id와 바뀐 필드), "
    "star.permanent(별 전체), star.blinded({id}), star.faded({id}), "
    "reply.born(이야기 전체), reply.blinded({id, star_id}), cosmos.updated({}, 선·은하 바뀜), "
    "resync(목록 다시 불러오기). "
    "연결 유지를 위해 주석(: ping)이 주기적으로 옵니다."
)


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {"description": _EVENTS_DOC, "content": {"text/event-stream": {}}},
        429: {"description": "연결 시도가 너무 많음"},
        503: {"description": "동시 구독 수 상한"},
    },
)
async def stream_stars(
    request: Request,
    ip_hash: str = Depends(client_ip_hash),
    redis_client: redis.Redis = Depends(get_redis),
    hub: EventHub = Depends(get_event_hub),
    anon_id: Optional[str] = Depends(optional_anon),
    store: StarStore = Depends(get_star_store),
):
    """별의 탄생·밝기 변화·영구 승격·블라인드·소멸을 실시간으로 받습니다."""
    await enforce(
        redis_client,
        Rule("stream", ip_hash, settings.rate_limit_stream_per_minute, 60),
    )
    blocked = await block_store.blocked_authors(redis_client, anon_id)
    try:
        sub = hub.subscribe(ip_hash)
    except HubFull:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="지금은 실시간 연결이 많아요. 잠시 후 다시 시도해 주세요.",
            headers={"Retry-After": "30"},
        )
    allow = None
    if blocked:

        async def allow(event: Event) -> bool:
            data = event.get("data") or {}
            if event.get("type") == REPLY_BORN and data.get("star_id") and data.get("id"):
                _, replies = await ss.star_author(redis_client, store, str(data["star_id"]))
                author = next((r.get("author_id") for r in replies if r.get("id") == data["id"]), None)
                return author not in blocked
            if event.get("type") not in (STAR_BORN, STAR_PERMANENT):
                return True
            post_id = data.get("id")
            if not post_id:
                return True
            author = await block_store.author_of(redis_client, store, str(post_id))
            return author not in blocked

    return _StarStream(
        lambda: hub.unsubscribe(sub),
        sse_stream(sub, hub, settings.sse_heartbeat_seconds, request.is_disconnected, allow),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # nginx 등 프록시가 이벤트를 모아 두지 않도록
            "X-Accel-Buffering": "no",
        },
    )
