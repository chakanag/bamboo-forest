"""
API 공통 의존성: 익명 사용자, 관리자, 클라이언트 IP, 영원히 남는 별 저장소, 금칙어 저장소,
베타 저장소(초대 코드·의견)
"""

from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.admin import AdminSession, admin_enabled, verify_admin_token
from app.core.anon import hash_ip, verify_token
from app.core.config import get_settings
from app.services.beta_store import SqliteBetaStore, build_beta_store
from app.services.blocklist_store import BlocklistStore, build_blocklist_store
from app.services.star_store import StarStore, build_star_store

_bearer = HTTPBearer(
    auto_error=False,
    description="POST /api/v1/auth/anonymous 로 받은 익명 토큰",
)

_admin_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="AdminBearer",
    description="POST /api/v1/admin/session 으로 받은 관리자 세션 토큰",
)

_star_store: Optional[StarStore] = None
_blocklist_store: Optional[BlocklistStore] = None
_beta_store: Optional[SqliteBetaStore] = None


def get_star_store() -> StarStore:
    """영원히 남는 별 저장소 (프로세스당 하나)"""
    global _star_store
    if _star_store is None:
        _star_store = build_star_store(get_settings())
    return _star_store


def get_blocklist_store() -> BlocklistStore:
    """금칙어 저장소 (프로세스당 하나)"""
    global _blocklist_store
    if _blocklist_store is None:
        _blocklist_store = build_blocklist_store(get_settings())
    return _blocklist_store


def get_beta_store() -> SqliteBetaStore:
    """초대 코드·의견 저장소 (프로세스당 하나)"""
    global _beta_store
    if _beta_store is None:
        _beta_store = build_beta_store(get_settings())
    return _beta_store


async def require_admin(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_admin_bearer),
) -> AdminSession:
    """관리자 세션이 꼭 필요한 요청. 관리자 기능이 꺼져 있으면 503입니다."""
    if not admin_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="관리자 기능이 꺼져 있어요. 서버에 ADMIN_PASSWORD를 설정해 주세요.",
        )
    session = verify_admin_token(credentials.credentials if credentials else None)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="관리자 로그인이 필요해요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return session


async def optional_anon(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Optional[str]:
    """토큰이 있으면 익명 ID, 없으면 None. 잘못된 토큰은 401입니다."""
    if credentials is None:
        return None
    anon_id = verify_token(credentials.credentials)
    if anon_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="익명 토큰이 올바르지 않아요. 새로 받아 주세요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return anon_id


async def require_anon(anon_id: Optional[str] = Depends(optional_anon)) -> str:
    """익명 토큰이 꼭 필요한 요청(작성·공감·신고)"""
    if anon_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="익명 토큰이 필요해요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return anon_id


def client_ip_hash(request: Request) -> str:
    """속도 제한용 IP 해시. 원래 IP는 저장하지 않습니다."""
    ip = request.client.host if request.client else "unknown"
    if get_settings().trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            ip = forwarded.split(",")[0].strip() or ip
    return hash_ip(ip)
