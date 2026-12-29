"""
관리자 API 스키마 (관리자 로그인, 금칙어 관리)
"""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.admin import ADMIN_NAME_PATTERN, DEFAULT_ADMIN_NAME


class AdminLoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=200, description="관리자 비밀번호")
    name: str = Field(
        DEFAULT_ADMIN_NAME,
        description="변경 이력에 남을 운영자 이름 (한글·영문·숫자·공백·_.-, 30자까지)",
    )

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip() or DEFAULT_ADMIN_NAME
        if not ADMIN_NAME_PATTERN.match(value):
            raise ValueError("이름은 한글·영문·숫자·공백·_.- 로 30자까지 적어 주세요.")
        return value


class AdminSessionInfo(BaseModel):
    name: str = Field(..., description="운영자 이름")
    expires_at: datetime = Field(..., description="세션이 끝나는 시각 (UTC)")


class AdminSessionResponse(AdminSessionInfo):
    token: str = Field(..., description="관리자 세션 토큰 (Authorization: Bearer)")


def _clean_word(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("금칙어를 적어 주세요.")
    return value


class BlockedWordCreate(BaseModel):
    word: str = Field(..., max_length=100, description="막을 표현")
    note: str = Field("", max_length=200, description="운영 메모 (왜 막는지 등)")
    active: bool = Field(True, description="켜져 있으면 글 검사에 씀")

    @field_validator("word")
    @classmethod
    def _word(cls, value: str) -> str:
        return _clean_word(value)

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        return value.strip()


class BlockedWordUpdate(BaseModel):
    word: Optional[str] = Field(None, max_length=100, description="막을 표현")
    note: Optional[str] = Field(None, max_length=200, description="운영 메모")
    active: Optional[bool] = Field(None, description="켜기/끄기")

    @field_validator("word")
    @classmethod
    def _word(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _clean_word(value)

    @field_validator("note")
    @classmethod
    def _note(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else value.strip()


class BlockedWord(BaseModel):
    id: int
    word: str = Field(..., description="운영자가 적은 그대로")
    normalized: str = Field(..., description="비교에 쓰는 값 (소문자, 공백·기호 제거)")
    active: bool
    note: str
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str


class BlockedWordListResponse(BaseModel):
    words: list[BlockedWord]
    total: int
    page: int
    per_page: int


class BlockedWordSnapshot(BaseModel):
    word: str
    active: bool
    note: str


class BlockedWordEvent(BaseModel):
    id: int
    word_id: int
    action: Literal["create", "update", "delete"]
    actor: str
    before: Optional[BlockedWordSnapshot] = None
    after: Optional[BlockedWordSnapshot] = None
    created_at: datetime


class BlockedWordEventListResponse(BaseModel):
    events: list[BlockedWordEvent]
    total: int
    page: int
    per_page: int


class AdminStar(BaseModel):
    """관리자가 보는 별: 블라인드된 별도 본문을 보여 줍니다."""

    id: str
    content: str = Field(..., description="본문 (블라인드돼도 그대로)")
    created_at: datetime
    status: str = Field(..., description="active, blinded, permanent")
    location: Literal["live", "permanent"] = Field(
        ..., description="live: 살아 있는 별(Redis), permanent: 영구 저장소"
    )
    views: int = 0
    recommendations: int = 0
    reports: int = 0
    score: int = 0
    ttl_seconds: int = Field(0, description="남은 수명 (초), 영원히 남는 별은 0")


class AuthorPauseCreate(BaseModel):
    """이 글을 쓴 사람의 쓰기 멈춤"""

    days: Literal[1, 7, 30] = Field(7, description="멈출 날 수")
    note: str = Field("", max_length=200, description="운영 메모 (이유)")

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        return value.strip()


class AuthorPause(BaseModel):
    """걸려 있는 쓰기 멈춤. 누구인지(익명 ID)는 싣지 않습니다."""

    id: str
    note: str
    by: str
    created_at: datetime
    until: datetime


class AdminStarListResponse(BaseModel):
    stars: list[AdminStar]
    total: int = Field(..., description="조건에 맞는 별 수 (살아 있는 별은 최근 1000개 안에서)")
    page: int
    per_page: int
