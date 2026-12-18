"""
글 분류 모델 (교체 가능한 검사기)

서버 안 검사(개인정보 패턴, 금칙어)를 통과한 글을 분류 모델에 한 번 더 물어볼 수
있습니다. 어떤 모델을 쓸지는 MODERATION_PROVIDER로 고르고, 새 모델은
ModerationProvider 모양(classify)만 맞추면 끼울 수 있습니다.

- none (기본): 분류 모델을 쓰지 않습니다.
- http: 직접 띄운 분류 서버를 부릅니다. 로컬 LLM(예: Ollama 앞에 얇은 서버)이나
  한국어 경량 분류 모델을 이 계약에 맞춰 두면 코드를 바꾸지 않고 붙일 수 있습니다.

http 계약
    요청: POST MODERATION_HTTP_URL
          {"input": "<글 내용>"}
          (MODERATION_HTTP_TOKEN이 있으면 Authorization: Bearer <값>)
    응답: 200 {"categories": ["hate", "self-harm/intent", ...]}
          걸린 카테고리만 담습니다. 아무것도 아니면 빈 목록입니다.

카테고리 이름 (모델이 이 이름으로 돌려주면 됩니다)
    sexual, sexual/minors, hate, hate/threatening, harassment,
    harassment/threatening, violence, violence/graphic, illicit, illicit/violent,
    self-harm, self-harm/intent, self-harm/instructions
    - MODERATION_BLOCK_CATEGORIES에 있는 카테고리면 글을 거절합니다.
    - self-harm, self-harm/intent면 막지 않고 도움 안내(109)를 붙입니다.

분류 모델에는 글 내용만 보냅니다. 익명 ID나 IP는 보내지 않습니다.
"""

from typing import Optional, Protocol

import httpx

from app.core.config import Settings


class ProviderError(Exception):
    """분류 모델을 부르지 못했거나 응답이 계약과 다릅니다."""


class ModerationProvider(Protocol):
    name: str

    async def classify(self, text: str) -> set[str]:
        """걸린 카테고리 이름들. 실패하면 ProviderError"""
        ...


class HttpModerationProvider:
    """직접 띄운 분류 서버 (로컬 LLM, 경량 모델 등)"""

    name = "http"

    def __init__(
        self,
        url: str,
        token: Optional[str] = None,
        timeout: float = 3.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.url = url
        self.token = token
        self.timeout = timeout
        self._transport = transport

    async def classify(self, text: str) -> set[str]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self._transport
            ) as client:
                response = await client.post(self.url, json={"input": text}, headers=headers)
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError(type(e).__name__) from e
        categories = body.get("categories") if isinstance(body, dict) else None
        if not isinstance(categories, list) or not all(isinstance(c, str) for c in categories):
            raise ProviderError("응답에 categories 목록이 없습니다")
        return {c.strip() for c in categories if c.strip()}


def build_provider(settings: Settings) -> Optional[ModerationProvider]:
    """설정에 맞는 분류 모델. none이면 None"""
    if settings.moderation_provider == "http":
        if not settings.moderation_http_url:
            raise RuntimeError("MODERATION_PROVIDER=http에는 MODERATION_HTTP_URL이 필요합니다.")
        return HttpModerationProvider(
            settings.moderation_http_url,
            token=settings.moderation_http_token,
            timeout=settings.moderation_http_timeout,
        )
    return None
