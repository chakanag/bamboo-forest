"""
실시간 별 이벤트 스트림 (SSE)

브라우저는 `new EventSource("/api/v1/stream")`로 구독합니다. 토큰은 필요 없습니다.
이벤트 종류와 data 모양은 app/services/events.py에 적혀 있습니다.
"""

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.api.deps import client_ip_hash
from app.core.config import get_redis, get_settings
from app.services.events import EventHub, HubFull, get_event_hub, sse_stream
from app.services.rate_limit import Rule, enforce

router = APIRouter(prefix="/api/v1", tags=["stream"])
settings = get_settings()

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
):
    """별의 탄생·밝기 변화·영구 승격·블라인드·소멸을 실시간으로 받습니다."""
    await enforce(
        redis_client,
        Rule("stream", ip_hash, settings.rate_limit_stream_per_minute, 60),
    )
    try:
        sub = hub.subscribe()
    except HubFull:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="지금은 실시간 연결이 많아요. 잠시 후 다시 시도해 주세요.",
            headers={"Retry-After": "30"},
        )
    return StreamingResponse(
        sse_stream(sub, hub, settings.sse_heartbeat_seconds, request.is_disconnected),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # nginx 등 프록시가 이벤트를 모아 두지 않도록
            "X-Accel-Buffering": "no",
        },
    )
