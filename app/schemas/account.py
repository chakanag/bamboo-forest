"""
선택 가입(패스키 + 복구 코드) 관련 Pydantic 스키마

이름·이메일·전화번호 칸은 없습니다. 응답에는 익명 ID도 싣지 않습니다.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.post import PostResponse
from app.schemas.system import ReplyResponse

CEREMONY = Field(..., min_length=8, max_length=64, description="options 응답의 ceremony_id")


class PasskeyOptions(BaseModel):
    """패스키를 만들거나 쓸 때 기기에 넘길 설정"""

    ceremony_id: str = Field(..., description="결과를 보낼 때 함께 보내는 값 (한 번만 쓸 수 있음)")
    public_key: dict[str, Any] = Field(
        ..., description="WebAuthn publicKey 설정 (JSON 모양, 바이트 값은 base64url)"
    )


class PasskeyResult(BaseModel):
    """기기가 돌려준 패스키 응답"""

    ceremony_id: str = CEREMONY
    credential: dict[str, Any] = Field(..., description="WebAuthn 응답 (toJSON 모양)")


class PasskeyLogin(PasskeyResult):
    link_device: bool = Field(
        True, description="이 기기의 익명 토큰을 함께 보냈으면 그 별도 계정에 이을지"
    )


class RecoveryCodeInput(BaseModel):
    recovery_code: str = Field(..., min_length=1, max_length=64)


class RecoveryLogin(RecoveryCodeInput):
    link_device: bool = True


class RecoveryCodeIssued(BaseModel):
    recovery_code: str = Field(..., description="지금 한 번만 보여 주는 복구 코드")


class SessionIssued(BaseModel):
    """로그인 결과"""

    token: str = Field(..., description="계정 세션 토큰. 익명 토큰 대신 Authorization: Bearer로 보냅니다")
    token_type: str = "bearer"
    linked_device: bool = Field(False, description="이 기기의 익명 ID가 이번에 계정에 이어졌는지")


class SignupResult(SessionIssued):
    recovery_code: str = Field(..., description="지금 한 번만 보여 주는 복구 코드")


class PasskeyInfo(BaseModel):
    id: int
    created_at: datetime
    last_used_at: Optional[datetime] = None
    synced: bool = Field(..., description="iCloud 키체인·Google 비밀번호 관리자 등에 동기화되는지")


class AccountInfo(BaseModel):
    created_at: datetime
    recovery_created_at: datetime
    passkeys: list[PasskeyInfo]
    sessions: int = Field(..., description="로그인한 기기 수 (이 기기 포함)")


class LoggedOutOthers(BaseModel):
    logged_out: int


class MyStory(BaseModel):
    reply: ReplyResponse
    star: PostResponse = Field(..., description="이 이야기가 이어진 별")


class MyStarsResponse(BaseModel):
    """내가 띄운 별과 쓴 이야기 (나에게만 보임)"""

    stars: list[PostResponse]
    stories: list[MyStory]
    has_account: bool = Field(..., description="가입한 상태로 봤는지")
