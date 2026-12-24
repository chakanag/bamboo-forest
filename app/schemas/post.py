"""
게시글 관련 Pydantic 스키마

API 요청/응답의 데이터 구조와 유효성 검증을 정의합니다.
"""

from datetime import datetime
from typing import Literal, Optional
from enum import Enum

from pydantic import BaseModel, Field, field_validator


class PostStatus(str, Enum):
    """게시글 상태"""

    ACTIVE = "active"  # 살아 있는 별 (수명 있음)
    BLINDED = "blinded"  # 신고로 가려진 별
    EXPIRED = "expired"
    PERMANENT = "permanent"  # 영원히 남는 별 (별자리)


class PostCreate(BaseModel):
    """
    게시글 생성 요청 스키마

    사용자로부터 받을 입력 데이터를 정의합니다.
    """

    content: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="게시글 내용 (최대 200자)",
    )
    content_type: Literal["text"] = Field(
        default="text",
        description="별의 콘텐츠 종류. 지금은 text만 받고, 이미지는 나중에 추가합니다.",
    )

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str) -> str:
        """게시글 내용 검증"""
        v = v.strip()
        if not v:
            raise ValueError("게시글 내용은 비워둘 수 없습니다.")
        return v


class PostResponse(BaseModel):
    """
    게시글 응답 스키마

    API 응답에서 클라이언트에게 반환할 데이터를 정의합니다.
    """

    id: str = Field(..., description="게시글 고유 ID")
    content_type: Literal["text"] = Field(default="text", description="콘텐츠 종류")
    content: str = Field(..., description="게시글 내용 (블라인드면 빈 문자열)")
    created_at: datetime = Field(..., description="생성 시각")
    ttl_seconds: int = Field(..., description="남은 수명 (초), 0이면 만료 또는 영원히 남는 별", ge=0)
    expires_at: Optional[datetime] = Field(
        None, description="사라질 예정 시각 (서버 계산). 영원히 남는 별은 null"
    )
    tags: list[str] = Field(default_factory=list, description="AI가 생성한 태그 목록")
    views: int = Field(default=0, description="조회수", ge=0)
    recommendations: int = Field(default=0, description="추천수", ge=0)
    reports: int = Field(default=0, description="신고수", ge=0)
    score: int = Field(default=0, description="밝기 점수 (1인 1회 조회·공감으로 오름)", ge=0)
    brightness: float = Field(
        default=0.0, description="밝기 0~1 (영구 기준 점수 대비, 영원히 남는 별은 1)", ge=0, le=1
    )
    status: PostStatus = Field(default=PostStatus.ACTIVE, description="게시글 상태")
    planets: int = Field(
        default=0,
        description="이 별에 이어 쓴 이야기(행성) 수. system_min_planets 이상이면 행성계",
        ge=0,
    )

    class Config:
        json_schema_extra = {
            "example": {
                "id": "post_123456",
                "content_type": "text",
                "content": "오늘 날씨가 정말 좋네요! ☀️",
                "created_at": "2026-01-13T23:30:00Z",
                "ttl_seconds": 480,
                "expires_at": "2026-01-13T23:38:00Z",
                "tags": ["일상", "감성"],
                "views": 42,
                "recommendations": 5,
                "reports": 0,
                "score": 67,
                "brightness": 0.67,
                "status": "active",
                "planets": 2,
            }
        }


class SupportNotice(BaseModel):
    """자해·자살 관련 글에 함께 보여줄 도움 안내"""

    message: str = Field(..., description="보여줄 안내 문구")
    phone: str = Field(..., description="상담 전화번호")


class PostCreateResponse(PostResponse):
    """
    별 생성 응답: 별 정보에 더해, 필요할 때 도움 안내를 함께 싣습니다.
    """

    support: Optional[SupportNotice] = Field(
        None, description="자해·자살 관련 글이면 도움 기관 안내, 아니면 null"
    )


class ContentRejectedDetail(BaseModel):
    """모더레이션으로 거절된 이유"""

    code: Literal["CONTENT_REJECTED"] = "CONTENT_REJECTED"
    reason: Literal["personal_info", "blocked_word", "unsafe", "moderation_unavailable"] = Field(
        ..., description="거절 사유 코드"
    )
    message: str = Field(..., description="사용자에게 보여줄 문구")


class ContentRejectedResponse(BaseModel):
    """별 생성이 모더레이션으로 거절됐을 때 (400)"""

    detail: ContentRejectedDetail


class PostListResponse(BaseModel):
    """
    게시글 목록 응답 스키마
    """

    posts: list[PostResponse]
    total: int = Field(..., description="전체 게시글 수")
    page: int = Field(..., description="현재 페이지")
    per_page: int = Field(..., description="페이지당 게시글 수")


class PostRecommendResponse(BaseModel):
    """
    게시글 추천 응답 스키마
    """

    success: bool = Field(..., description="이번 공감이 반영됐는지")
    already_recommended: bool = Field(False, description="이미 공감한 별인지")
    recommendations: int = Field(..., description="업데이트된 공감수")
    ttl_seconds: int = Field(..., description="남은 수명 (초), 영원히 남는 별은 0")
    score: int = Field(0, description="밝기 점수")
    brightness: float = Field(0.0, description="밝기 0~1")
    is_permanent: bool = Field(False, description="영원히 남는 별인지")
    promoted: bool = Field(False, description="이번 공감으로 영원히 남는 별이 됐는지")
    message: Optional[str] = Field(None, description="결과 메시지")

    class Config:
        json_schema_extra = {
            "example": {
                "success": True,
                "already_recommended": False,
                "recommendations": 12,
                "ttl_seconds": 3900,
                "score": 65,
                "brightness": 0.65,
                "is_permanent": False,
                "promoted": False,
                "message": None,
            }
        }


class PostReportResponse(BaseModel):
    """
    게시글 신고 응답 스키마
    """

    success: bool = Field(..., description="이번 신고가 반영됐는지")
    already_reported: bool = Field(False, description="이미 신고한 별인지")
    reports: int = Field(..., description="업데이트된 신고수")
    message: Optional[str] = Field(None, description="신고 결과 메시지")

    class Config:
        json_schema_extra = {
            "example": {
                "success": True,
                "already_reported": False,
                "reports": 1,
                "message": "게시글이 신고되었습니다.",
            }
        }


class AnonTokenRequest(BaseModel):
    """
    익명 토큰 발급 요청 (본문은 선택)

    서버에서 사람 확인이 켜져 있으면 Turnstile 위젯이 준 응답 토큰을 담아 보냅니다.
    클로즈드 베타(BETA_INVITE_REQUIRED)에서는 초대 코드도 담아 보냅니다.
    """

    turnstile_token: Optional[str] = Field(
        None, max_length=2048, description="Cloudflare Turnstile 응답 토큰 (사람 확인이 켜졌을 때)"
    )
    invite_code: Optional[str] = Field(
        None, max_length=64, description="초대 코드 (클로즈드 베타에서 초대 코드가 필요할 때)"
    )


class HumanCheckDetail(BaseModel):
    """사람 확인이 필요하거나 실패했을 때 (403)"""

    code: Literal["HUMAN_CHECK_REQUIRED"] = "HUMAN_CHECK_REQUIRED"
    provider: Literal["turnstile"] = "turnstile"
    site_key: str = Field(..., description="위젯을 띄울 때 쓰는 공개 사이트 키")
    message: str = Field(..., description="사용자에게 보여줄 문구")


class HumanCheckRequiredResponse(BaseModel):
    detail: HumanCheckDetail


class AnonTokenResponse(BaseModel):
    """
    익명 토큰 발급 응답

    클라이언트는 token을 기기에 저장해 두고 요청마다
    `Authorization: Bearer <token>` 헤더로 보냅니다.
    """

    token: str = Field(..., description="익명 토큰")
    token_type: Literal["bearer"] = "bearer"


class ErrorResponse(BaseModel):
    """
    에러 응답 스키마 (표준화)
    """

    error: str = Field(..., description="에러 유형")
    message: str = Field(..., description="에러 메시지")
    detail: Optional[str] = Field(None, description="상세 에러 정보 (디버깅용)")

    class Config:
        json_schema_extra = {
            "example": {
                "error": "POST_NOT_FOUND",
                "message": "게시글을 찾을 수 없습니다.",
                "detail": "post_id=invalid_123 not found in Redis or Supabase",
            }
        }
