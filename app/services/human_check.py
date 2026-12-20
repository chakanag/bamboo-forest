"""
사람 확인 (Cloudflare Turnstile)

웹은 Turnstile 위젯에서 받은 일회용 응답 토큰을 익명 토큰 발급 요청에 담아 보내고,
서버는 Cloudflare의 siteverify API로 그 토큰이 진짜인지 확인합니다.

- TURNSTILE_SITE_KEY와 TURNSTILE_SECRET_KEY를 둘 다 넣었을 때만 켜집니다.
- 사람의 IP는 Cloudflare에 보내지 않습니다(선택 항목이라 익명성을 위해 뺍니다).
- Cloudflare에 닿지 못하면 HumanCheckUnavailable을 던집니다. 토큰 발급은 이때 거절합니다
  (봇 방지가 꺼진 채로 열리는 것보다 잠깐 막히는 편이 안전해서).
"""

from dataclasses import dataclass, field
from typing import Optional

import httpx
from loguru import logger

from app.core.config import Settings

MAX_TOKEN_LENGTH = 2048  # Cloudflare 문서상 응답 토큰 최대 길이


class HumanCheckUnavailable(Exception):
    """확인 서버에 닿지 못했거나 이상한 응답을 받음"""


@dataclass
class HumanCheckResult:
    success: bool
    error_codes: list[str] = field(default_factory=list)
    hostname: Optional[str] = None


async def verify_turnstile(
    token: Optional[str],
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> HumanCheckResult:
    """Turnstile 응답 토큰을 확인합니다. 꺼져 있으면 늘 통과입니다."""
    if not settings.turnstile_enabled:
        return HumanCheckResult(success=True)

    token = (token or "").strip()
    if not token:
        return HumanCheckResult(success=False, error_codes=["missing-input-response"])
    if len(token) > MAX_TOKEN_LENGTH:
        return HumanCheckResult(success=False, error_codes=["invalid-input-response"])

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=settings.turnstile_timeout)
    try:
        response = await http.post(
            settings.turnstile_verify_url,
            data={"secret": settings.turnstile_secret_key, "response": token},
        )
        if response.status_code >= 500:
            raise HumanCheckUnavailable(f"siteverify {response.status_code}")
        body = response.json()
    except HumanCheckUnavailable:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise HumanCheckUnavailable(str(exc)) from exc
    finally:
        if owns_client:
            await http.aclose()

    if not isinstance(body, dict):
        raise HumanCheckUnavailable("siteverify 응답 형식이 이상함")

    codes = [str(c) for c in body.get("error-codes") or []]
    hostname = body.get("hostname")
    success = body.get("success") is True

    # 비밀 키가 틀렸거나 요청 형식이 잘못된 건 사람 잘못이 아니라 서버 설정 문제입니다.
    if not success and any(c in ("invalid-input-secret", "missing-input-secret") for c in codes):
        logger.error("Turnstile 비밀 키가 맞지 않아요. TURNSTILE_SECRET_KEY를 확인하세요.")
        raise HumanCheckUnavailable("invalid secret")

    allowed = settings.turnstile_hostnames
    if success and allowed and (not isinstance(hostname, str) or hostname.lower() not in allowed):
        logger.warning(f"Turnstile hostname이 허용 목록에 없음: {hostname!r}")
        return HumanCheckResult(success=False, error_codes=["hostname-mismatch"], hostname=hostname)

    return HumanCheckResult(success=success, error_codes=codes, hostname=hostname)
