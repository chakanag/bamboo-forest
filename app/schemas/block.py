"""사용자 차단 응답 모양"""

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
