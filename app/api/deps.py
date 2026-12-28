"""
API 공통 의존성: 익명 사용자, 가입한 사용자, 관리자, 클라이언트 IP, 영원히 남는 별 저장소,
금칙어 저장소, 베타 저장소(초대 코드·의견), 계정 저장소

사용자 토큰은 두 가지이고 같은 Authorization 헤더로 받습니다.
- 익명 토큰(v1...): 가입하지 않은 사람. 토큰 안의 익명 ID를 그대로 씁니다.
- 계정 세션(acc1...): 가입한 사람. 계정의 대표 익명 ID로 바꿔 씁니다.
그래서 별 쓰기·공감 같은 API는 가입했는지 알 필요가 없고, 응답에도 드러나지 않습니다.
"""

import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.account_tokens import hash_session_token, is_session_token
from app.core.admin import AdminSession, admin_enabled, verify_admin_token
from app.core.anon import hash_ip, verify_token
from app.core.config import get_settings
from app.services.account_store import AccountSession, SqliteAccountStore, build_account_store
from app.services.beta_store import SqliteBetaStore, build_beta_store
from app.services.blocklist_store import BlocklistStore, build_blocklist_store
from app.services.star_store import StarStore, build_star_store

_bearer = HTTPBearer(
    auto_error=False,
    description="POST /api/v1/auth/anonymous 로 받은 익명 토큰, 또는 가입한 사람의 계정 세션 토큰",
)

_admin_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="AdminBearer",
    description="POST /api/v1/admin/session 으로 받은 관리자 세션 토큰",
)

_star_store: Optional[StarStore] = None
_blocklist_store: Optional[BlocklistStore] = None
_beta_store: Optional[SqliteBetaStore] = None
_account_store: Optional[SqliteAccountStore] = None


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


def get_account_store() -> SqliteAccountStore:
    """계정 저장소 (프로세스당 하나)"""
    global _account_store
    if _account_store is None:
        _account_store = build_account_store(get_settings())
    return _account_store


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


def _session_expired() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "SESSION_EXPIRED", "message": "로그인이 풀렸어요. 다시 로그인해 주세요."},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def optional_session(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    accounts: SqliteAccountStore = Depends(get_account_store),
) -> Optional[AccountSession]:
    """계정 세션 토큰이면 세션, 아니면(토큰이 없거나 익명 토큰) None. 끝난 세션은 401입니다."""
    if credentials is None or not is_session_token(credentials.credentials):
        return None
    session = await accounts.get_session(hash_session_token(credentials.credentials))
    if session is None:
        raise _session_expired()
    return session


async def device_anon(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    accounts: SqliteAccountStore = Depends(get_account_store),
) -> Optional[str]:
    """
    이 기기의 익명 ID (가입·로그인할 때 계정에 이을 ID). 아직 어느 계정에도 이어지지 않은
    익명 토큰을 직접 보냈을 때만 돌려주므로, 남의 익명 ID를 가져올 수 없습니다.
    """
    if credentials is None:
        return None
    anon_id = verify_token(credentials.credentials)
    if anon_id is None or await accounts.is_claimed(anon_id):
        return None
    return anon_id


async def optional_anon(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    session: Optional[AccountSession] = Depends(optional_session),
    anon_id: Optional[str] = Depends(device_anon),
) -> Optional[str]:
    """
    토큰이 있으면 익명 ID, 없으면 None. 잘못된 토큰은 401입니다.
    계정에 이어진 익명 ID의 옛 토큰도 401입니다 (그 ID는 로그인해야 쓸 수 있음).
    """
    if credentials is None:
        return None
    if session is not None:
        return session.main_anon_id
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


async def my_anon_ids(
    anon_id: Optional[str] = Depends(optional_anon),
    session: Optional[AccountSession] = Depends(optional_session),
    accounts: SqliteAccountStore = Depends(get_account_store),
) -> frozenset[str]:
    """요청한 사람의 익명 ID 전부. 가입했으면 이어진 ID를 모두, 아니면 자기 것 하나(없으면 빈 집합)."""
    if anon_id is None:
        return frozenset()
    if session is None:
        return frozenset({anon_id})
    return await accounts.identities_with(anon_id)


async def require_session(
    session: Optional[AccountSession] = Depends(optional_session),
) -> AccountSession:
    """로그인이 꼭 필요한 요청(계정 관리)"""
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ACCOUNT_REQUIRED", "message": "로그인이 필요해요."},
        )
    return session


async def require_recent_session(
    session: AccountSession = Depends(require_session),
) -> AccountSession:
    """방금 본인 확인을 한 세션이 필요한 요청(탈퇴, 패스키·복구 코드 바꾸기)"""
    age = datetime.now(timezone.utc) - session.verified_at
    if age.total_seconds() > get_settings().account_reauth_seconds:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "REAUTH_REQUIRED", "message": "안전을 위해 한 번 더 확인할게요."},
        )
    return session


_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def is_valid_id(value: str) -> bool:
    """별·이야기 ID 모양인지. ID는 저장소 키에 들어가므로 정해진 글자만 받습니다."""
    return _ID.fullmatch(value) is not None


def _checked(value: str) -> str:
    if not is_valid_id(value):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="게시글을 찾을 수 없습니다."
        )
    return value


def star_id_param(post_id: str = Path(...)) -> str:
    """주소의 별 ID. 모양이 다르면 없는 별과 같은 404입니다."""
    return _checked(post_id)


def reply_id_param(reply_id: str = Path(...)) -> str:
    """주소의 이야기 ID"""
    return _checked(reply_id)


def client_ip_hash(request: Request) -> str:
    """속도 제한용 IP 해시. 원래 IP는 저장하지 않습니다."""
    ip = request.client.host if request.client else "unknown"
    if get_settings().trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            ip = forwarded.split(",")[-1].strip() or ip
    return hash_ip(ip)
