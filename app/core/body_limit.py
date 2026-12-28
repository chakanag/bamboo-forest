"""
요청 본문 크기 상한

본문을 읽는 일은 토큰 확인보다 먼저 일어나서, 상한이 없으면 큰 본문이 그대로 메모리에 쌓입니다.
상한까지만 먼저 받아 보고, 넘으면 나머지를 읽지 않고 413으로 거절합니다.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_NO_BODY = ("GET", "HEAD", "OPTIONS")


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_bytes <= 0 or scope["method"] in _NO_BODY:
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name == b"content-length" and value.isdigit() and int(value) > self.max_bytes:
                await self._reject(scope, receive, send)
                return

        # 크기를 적지 않고 나눠 보내는 본문도 있어서 받은 만큼 셉니다.
        messages: list[Message] = []
        size = 0
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > self.max_bytes:
                await self._reject(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        async def replay() -> Message:
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=413,
            content={"detail": "보낸 내용이 너무 커요."},
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)
