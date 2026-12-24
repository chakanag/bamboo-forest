"""
서버 오류 세기

API가 5xx를 돌려주면 익명 통계의 오류 수에 더하고 최근 오류 목록에 남깁니다.
관리자 화면 "베타 지표"에서 오류가 늘어나는지 봅니다. 요청 본문·IP·토큰은 남기지 않습니다.

- 엔드포인트가 HTTPException(500 등)을 낸 경우: 이 미들웨어가 응답 상태를 보고 셉니다.
- 처리되지 않은 예외: main.py의 전역 예외 처리기가 셉니다 (이 미들웨어 바깥에서 응답하므로
  여기서는 두 번 세지 않습니다).

스트리밍(SSE)을 막지 않도록 순수 ASGI 미들웨어로 씁니다.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_redis
from app.services import metrics


async def resolve_redis(app):
    """테스트에서 바꿔 끼운 Redis 의존성이 있으면 그것을 씁니다."""
    overrides = getattr(app, "dependency_overrides", {}) or {}
    factory = overrides.get(get_redis, get_redis)
    return await factory()


def route_path(scope: Scope) -> str:
    """경로 템플릿(/api/v1/posts/{post_id})이 있으면 그것을, 없으면 실제 경로를 씁니다."""
    route = scope.get("route")
    template = getattr(route, "path", None)
    return template or scope.get("path", "")


async def count_error(scope: Scope, kind: str) -> None:
    try:
        redis_client = await resolve_redis(scope.get("app"))
        await metrics.record_error(redis_client, scope.get("method", ""), route_path(scope), kind)
    except Exception:
        # 통계 때문에 응답이 실패하면 안 됩니다.
        pass


class ErrorMetricsMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        status_code = {"value": 0}

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_code["value"] = int(message.get("status", 0))
            await send(message)

        await self.app(scope, receive, capture)
        if status_code["value"] >= 500:
            await count_error(scope, f"HTTP {status_code['value']}")
