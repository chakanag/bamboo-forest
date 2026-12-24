"""
행성계·은하 관련 Pydantic 스키마

- 이야기(행성): 별 하나에 이어 쓴 짧은 글. 부모 별과 함께 살고 함께 사라집니다.
- 행성계: 이야기가 system_min_planets개 이상 모인 별
- 은하: 사람들이 이은 행성계가 galaxy_min_systems개 이상 이어진 묶음
"""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.post import PostResponse, SupportNotice

ReplyStatus = Literal["active", "blinded", "permanent"]


class ReplyCreate(BaseModel):
    """이야기 쓰기 요청"""

    content: str = Field(..., min_length=1, max_length=200, description="이야기 내용 (최대 200자)")

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("이야기 내용은 비워둘 수 없습니다.")
        return v


class ReplyResponse(BaseModel):
    """이야기(행성) 하나"""

    id: str = Field(..., description="이야기 고유 ID")
    star_id: str = Field(..., description="이 이야기가 이어진 별 ID")
    content: str = Field(..., description="이야기 내용 (가려졌으면 빈 문자열)")
    created_at: datetime = Field(..., description="쓴 시각")
    recommendations: int = Field(default=0, ge=0, description="공감수")
    reports: int = Field(default=0, ge=0, description="신고수")
    status: ReplyStatus = Field(
        default="active",
        description="active: 별과 함께 사는 이야기, permanent: 영원히 남는 별의 이야기, blinded: 가려짐",
    )


class ReplyListResponse(BaseModel):
    """별 하나의 이야기 목록 (쓴 순서)"""

    star_id: str
    replies: list[ReplyResponse]
    total: int = Field(..., description="이야기 수")
    is_system: bool = Field(..., description="행성계인지 (이야기가 기준 수 이상)")
    system_min_planets: int = Field(..., description="행성계가 되는 이야기 수")


class StarAfterReply(BaseModel):
    """이야기가 달린 뒤 부모 별의 상태"""

    id: str
    planets: int = Field(..., ge=0)
    is_system: bool
    ttl_seconds: int = Field(..., ge=0, description="남은 수명. 영원히 남는 별은 0")
    expires_at: Optional[datetime] = None
    score: int = Field(0, ge=0)
    brightness: float = Field(0.0, ge=0, le=1)
    status: Literal["active", "permanent"]


class ReplyCreateResponse(BaseModel):
    """이야기 쓰기 응답"""

    reply: ReplyResponse
    star: StarAfterReply
    became_system: bool = Field(False, description="이번 이야기로 행성계가 됐는지")
    support: Optional[SupportNotice] = Field(
        None, description="자해·자살 관련 글이면 도움 기관 안내, 아니면 null"
    )


class ReplyReactResponse(BaseModel):
    """이야기 공감·신고 결과"""

    success: bool = Field(..., description="이번 반응이 반영됐는지")
    duplicate: bool = Field(False, description="이미 같은 반응을 했는지")
    recommendations: int = Field(..., ge=0)
    reports: int = Field(..., ge=0)
    status: ReplyStatus
    message: Optional[str] = None


class LinkCreate(BaseModel):
    """다른 행성계에 잇기 요청"""

    target_id: str = Field(..., min_length=1, max_length=64, description="이을 다른 행성계(별) ID")


class LinkResponse(BaseModel):
    """잇기 요청·수락 결과"""

    state: Literal["linked", "requested"] = Field(
        ..., description="linked: 선이 이어짐, requested: 상대 별지기의 수락을 기다림"
    )
    newly_linked: bool = Field(False, description="이번에 선이 이어졌는지")
    message: Optional[str] = None


class LinkItem(BaseModel):
    """이 행성계와 다른 행성계 사이의 선이나 요청"""

    star: PostResponse
    state: Literal["linked", "outgoing", "incoming"] = Field(
        ...,
        description="linked: 이어짐, outgoing: 이쪽에서 요청함, incoming: 저쪽에서 요청이 옴",
    )


class LinkListResponse(BaseModel):
    """행성계 하나의 선. 요청(outgoing·incoming)은 별지기에게만 보여 줍니다."""

    star_id: str
    is_keeper: bool = Field(..., description="요청한 익명 ID가 이 행성계의 별지기인지")
    links: list[LinkItem]


class LinkSuggestion(BaseModel):
    star: PostResponse
    similarity: float = Field(..., ge=0, le=1, description="별과 이야기 글이 겹치는 정도")


class LinkSuggestionResponse(BaseModel):
    """이 행성계와 이어 볼 만한 행성계 (비슷한 이야기 순)"""

    star_id: str
    suggestions: list[LinkSuggestion]


class CosmosLink(BaseModel):
    """서로 허락해 이어진 두 행성계 (a < b)"""

    a: str
    b: str


class Galaxy(BaseModel):
    """이어진 행성계 묶음"""

    id: str = Field(..., description="은하 ID (가장 작은 별 ID로 만듭니다)")
    star_ids: list[str] = Field(..., description="은하에 속한 행성계(별) ID")


class CosmosResponse(BaseModel):
    """우주 전체의 선과 은하"""

    links: list[CosmosLink]
    galaxies: list[Galaxy]
    system_min_planets: int
    galaxy_min_systems: int


class AdminReply(BaseModel):
    """관리자용 이야기 (가려진 이야기도 본문을 보여 줍니다)"""

    id: str
    star_id: str
    content: str
    created_at: datetime
    recommendations: int = 0
    reports: int = 0
    status: ReplyStatus
    location: Literal["live", "permanent"]
