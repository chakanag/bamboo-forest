"""클로즈드 베타 스키마: 초대 코드, 의견, 베타 지표, 상태 확인"""

from datetime import date, datetime
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

FeedbackKind = Literal["bug", "idea", "other"]
FeedbackStatus = Literal["new", "done"]


class BetaInfo(BaseModel):
    """웹이 처음 열릴 때 보는 설정: 베타 초대 코드, 선택 가입"""

    invite_required: bool = Field(..., description="익명 ID를 받을 때 초대 코드가 필요한지")
    signup_open: bool = Field(True, description="선택 가입을 받고 있는지")
    signup_opens_on: Optional[date] = Field(None, description="아직 안 열었으면 가입을 여는 날")


class InviteRequiredDetail(BaseModel):
    """초대 코드가 필요하거나 맞지 않을 때 (403)"""

    code: Literal["INVITE_REQUIRED", "INVITE_INVALID"]
    message: str


class InviteRequiredResponse(BaseModel):
    detail: InviteRequiredDetail


# 의견 ---------------------------------------------------------------------


class FeedbackCreate(BaseModel):
    kind: FeedbackKind = "bug"
    message: str = Field(..., min_length=1, max_length=1000)
    # 어느 화면에서 보냈는지 (경로만, 예: /star/post_abc)
    page: str = Field("", max_length=200)

    @field_validator("message")
    @classmethod
    def _strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("내용을 적어 주세요.")
        return value

    @field_validator("page")
    @classmethod
    def _path_only(cls, value: str) -> str:
        # 주소 전체가 와도 경로만 남깁니다 (검색어·조각 등은 버림).
        value = value.strip()
        if "://" in value:
            value = urlsplit(value).path or "/"
        return value.split("?", 1)[0].split("#", 1)[0][:200]


class FeedbackCreated(BaseModel):
    id: int
    message: str = "의견 고마워요. 꼼꼼히 읽어 볼게요."


class Feedback(BaseModel):
    id: int
    kind: FeedbackKind
    message: str
    page: str
    status: FeedbackStatus
    created_at: datetime


class FeedbackList(BaseModel):
    items: list[Feedback]
    total: int
    page: int
    per_page: int


class FeedbackUpdate(BaseModel):
    status: FeedbackStatus


# 초대 코드 ------------------------------------------------------------------


class InviteCreate(BaseModel):
    # 비워 두면 서버가 8자리 코드를 만듭니다.
    code: Optional[str] = Field(None, max_length=32)
    note: str = Field("", max_length=100)
    max_uses: int = Field(0, ge=0, le=100000, description="0이면 무제한")
    expires_at: Optional[datetime] = None


class InviteUpdate(BaseModel):
    note: Optional[str] = Field(None, max_length=100)
    max_uses: Optional[int] = Field(None, ge=0, le=100000)
    active: Optional[bool] = None
    expires_at: Optional[datetime] = None
    # True면 만료일을 지웁니다 (expires_at=None과 "안 바꿈"을 구분하려고 따로 둠)
    clear_expires_at: bool = False


class Invite(BaseModel):
    id: int
    code: str
    note: str
    max_uses: int
    uses: int
    active: bool
    expires_at: Optional[datetime]
    created_at: datetime
    created_by: str


class InviteList(BaseModel):
    invites: list[Invite]


# 베타 지표 -------------------------------------------------------------------


class MetricsDay(BaseModel):
    date: str
    active: int = Field(..., description="그날 활동한 익명 ID 수 (대략값)")
    new_devices: int
    invites_used: int
    stars: int
    views: int
    recommends: int
    reports: int
    permanent: int
    faded: int
    feedback: int
    errors: int


class RecentError(BaseModel):
    at: datetime
    method: str
    path: str
    kind: str


class MetricsSummary(BaseModel):
    days: list[MetricsDay]
    weekly_active: int = Field(..., description="최근 7일 동안 활동한 익명 ID 수 (대략값)")
    totals: dict[str, int]
    recent_errors: list[RecentError]


# 상태 확인 ---------------------------------------------------------------------


class HealthStatus(BaseModel):
    status: Literal["ok", "degraded"]
    checks: dict[str, Literal["ok", "fail"]]
