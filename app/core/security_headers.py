"""
API 응답 보안 헤더

운영에서는 Caddy가 사이트 전체에 보안 헤더를 붙이지만, API를 다른 프록시 뒤에 두거나
바로 열어도 기본 보호가 되도록 API에서도 붙입니다.

- 모든 응답: X-Content-Type-Options, Referrer-Policy, X-Frame-Options
- 익명 토큰·계정·내 별·관리자 API 응답: Cache-Control: no-store (토큰이 캐시에 남지 않도록)

스트리밍(SSE)을 막지 않도록 순수 ASGI 미들웨어로 씁니다.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

NO_STORE_PREFIXES = ("/api/v1/auth", "/api/v1/account", "/api/v1/me", "/api/v1/admin")

_BASE_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
]


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        no_store = scope.get("path", "").startswith(NO_STORE_PREFIXES)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in _BASE_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                if no_store:
                    headers = [(n, v) for n, v in headers if n.lower() != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
