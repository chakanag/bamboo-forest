"""
계정 세션 토큰과 복구 코드

가입은 선택입니다. 가입한 사람은 익명 토큰(v1...) 대신 계정 세션 토큰을 같은
`Authorization: Bearer` 헤더로 보냅니다. 서버는 세션을 계정의 대표 익명 ID로 바꿔 쓰므로
별 쓰기·공감 같은 기존 API는 그대로입니다.

- 세션 토큰: acc1.<임의값 32바이트>. 서버에는 해시만 저장하고, 로그아웃하면 바로 무효가 됩니다.
- 복구 코드: 헷갈리는 글자를 뺀 25글자(약 123비트). 서버에는 해시만 저장하므로 다시 보여 줄 수
  없습니다. 임의성이 충분해서 느린 해시 없이 SHA-256을 씁니다.
"""

import hashlib
import secrets
from typing import Optional

from app.services.beta_store import CODE_ALPHABET

SESSION_PREFIX = "acc1."
RECOVERY_LENGTH = 25
RECOVERY_GROUP = 5


def _hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"salstar:{kind}:{value}".encode()).hexdigest()


def is_session_token(token: str) -> bool:
    return token.startswith(SESSION_PREFIX)


def new_session_token() -> str:
    return SESSION_PREFIX + secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    return _hash("session", token)


def new_recovery_code() -> str:
    """보여 줄 모양의 복구 코드 (예: ABCDE-FGHJK-MNPQR-STUVW-XYZ23)"""
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(RECOVERY_LENGTH))
    return "-".join(
        raw[i : i + RECOVERY_GROUP] for i in range(0, RECOVERY_LENGTH, RECOVERY_GROUP)
    )


def normalize_recovery_code(code: str) -> Optional[str]:
    """띄어쓰기·하이픈·대소문자를 무시합니다. 모양이 틀리면 None."""
    value = "".join(ch for ch in code.upper() if ch.isalnum())
    if len(value) != RECOVERY_LENGTH or any(ch not in CODE_ALPHABET for ch in value):
        return None
    return value


def hash_recovery_code(code: str) -> Optional[str]:
    value = normalize_recovery_code(code)
    return _hash("recovery", value) if value else None
