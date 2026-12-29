"""글 숨기기 응답 모양 (필드 이름은 앱과 맞춰 둔 그대로입니다)"""

from typing import Optional

from pydantic import BaseModel


class BlockResponse(BaseModel):
    success: bool
    already_blocked: bool = False
    blocked_count: int
    message: Optional[str] = None


class BlockSummary(BaseModel):
    blocked_count: int


class BlockClearResponse(BaseModel):
    cleared: int
