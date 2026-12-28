"""
익명 식별

가입 없이 기기마다 익명 토큰을 하나 발급합니다. 서버는 토큰 안의 익명 ID만 알고
그 사람이 누구인지는 모릅니다. 토큰은 서버 비밀키로 서명해 위조를 막고, 서버에
따로 저장하지 않습니다(stateless).

토큰 형식: v1.<anon_id>.<서명>
클라이언트는 요청마다 `Authorization: Bearer <토큰>` 헤더로 보냅니다.
웹·iOS·Android가 같은 방식을 씁니다.
"""

import base64
import hashlib
import hmac
import ipaddress
import secrets
from typing import Optional

from loguru import logger

from app.core.config import get_settings

TOKEN_VERSION = "v1"

_runtime_secret: Optional[str] = None


def _secret() -> bytes:
    global _runtime_secret
    configured = get_settings().anon_token_secret
    if configured:
        return configured.encode()
    if _runtime_secret is None:
        _runtime_secret = secrets.token_urlsafe(32)
        logger.warning(
            "ANON_TOKEN_SECRET이 없어 임시 키를 만들었습니다. "
            "서버를 다시 켜면 기존 익명 토큰이 모두 무효가 됩니다."
        )
    return _runtime_secret.encode()


def _sign(message: str) -> str:
    digest = hmac.new(_secret(), message.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def issue_token() -> tuple[str, str]:
    """새 익명 ID와 토큰을 만듭니다. (anon_id, token)"""
    anon_id = f"anon_{secrets.token_hex(12)}"
    payload = f"{TOKEN_VERSION}.{anon_id}"
    return anon_id, f"{payload}.{_sign(payload)}"


def verify_token(token: Optional[str]) -> Optional[str]:
    """토큰이 맞으면 익명 ID를, 아니면 None을 돌려줍니다."""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_VERSION:
        return None
    version, anon_id, signature = parts
    if not anon_id.startswith("anon_") or len(anon_id) > 64:
        return None
    expected = _sign(f"{version}.{anon_id}")
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        return None
    return anon_id


def network_of(ip: str) -> str:
    """
    속도 제한에서 한 곳으로 볼 주소. IPv6는 한 집에 /64를 통째로 주므로 앞 64비트만 봅니다.
    IPv4는 그대로 둡니다.
    """
    try:
        address = ipaddress.ip_address(ip.strip().strip("[]").split("%")[0])
    except ValueError:
        return ip
    if address.version == 4:
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))


def hash_ip(ip: str) -> str:
    """IP를 그대로 저장하지 않도록 서버 키로 해시한 값 (속도 제한용)"""
    ip = network_of(ip)
    digest = hmac.new(_secret(), f"ip:{ip}".encode(), hashlib.sha256).hexdigest()
    return digest[:24]
