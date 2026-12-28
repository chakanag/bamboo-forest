"""
관리자 인증

운영자는 서버 설정의 관리자 비밀번호(ADMIN_PASSWORD)로 로그인해 짧게 쓰는 관리자
세션 토큰을 받습니다. 비밀번호 자체는 브라우저에 남기지 않습니다.

- ADMIN_PASSWORD가 없거나 12자보다 짧으면 관리자 기능은 꺼져 있습니다.
- 세션 토큰은 비밀번호에서 만든 키로 서명합니다. 비밀번호를 바꾸면 기존 세션은
  모두 무효가 됩니다. 서버에 따로 저장하지 않습니다(stateless).
- 토큰에는 운영자가 로그인할 때 적은 이름이 들어가고, 금칙어 변경 이력에 남습니다.

토큰 형식: adm1.<만료 유닉스 시각>.<이름(base64url)>.<임의값>.<서명>
요청마다 `Authorization: Bearer <토큰>` 헤더로 보냅니다.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from typing import Optional

from app.core.config import get_settings

TOKEN_VERSION = "adm1"
MIN_PASSWORD_LENGTH = 12
DEFAULT_ADMIN_NAME = "관리자"
ADMIN_NAME_PATTERN = re.compile(r"^[0-9A-Za-z가-힣 _.-]{1,30}$")


@dataclass(frozen=True)
class AdminSession:
    name: str
    expires_at: int


def admin_enabled() -> bool:
    password = get_settings().admin_password
    return bool(password) and len(password) >= MIN_PASSWORD_LENGTH


def _key() -> bytes:
    password = get_settings().admin_password or ""
    return hmac.new(password.encode(), b"bamboo-forest admin session v1", hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(message: str) -> str:
    return _b64(hmac.new(_key(), message.encode(), hashlib.sha256).digest())


def check_password(candidate: str) -> bool:
    """길이가 새지 않도록 해시끼리 비교합니다."""
    if not admin_enabled():
        return False
    expected = hashlib.sha256((get_settings().admin_password or "").encode()).digest()
    given = hashlib.sha256(candidate.encode()).digest()
    return hmac.compare_digest(expected, given)


def issue_admin_token(name: str, now: Optional[float] = None) -> tuple[str, int]:
    """(토큰, 만료 유닉스 시각)"""
    expires_at = int(now if now is not None else time.time()) + get_settings().admin_session_ttl
    payload = f"{TOKEN_VERSION}.{expires_at}.{_b64(name.encode())}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(payload)}", expires_at


def verify_admin_token(token: Optional[str], now: Optional[float] = None) -> Optional[AdminSession]:
    """맞고 만료되지 않았으면 세션을, 아니면 None을 돌려줍니다."""
    if not token or not admin_enabled():
        return None
    parts = token.split(".")
    if len(parts) != 5 or parts[0] != TOKEN_VERSION:
        return None
    version, expires, name_b64, nonce, signature = parts
    if not hmac.compare_digest(
        signature.encode(), _sign(f"{version}.{expires}.{name_b64}.{nonce}").encode()
    ):
        return None
    try:
        expires_at = int(expires)
        name = _unb64(name_b64).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    if expires_at <= int(now if now is not None else time.time()):
        return None
    return AdminSession(name=name, expires_at=expires_at)
