"""
같은 네트워크(IP)에서 한 별에 반영하는 반응 수 상한

익명 토큰은 가입 없이 받을 수 있어서, 한 사람이 토큰을 여러 개 받아 같은 별에 공감을
몰아주면 별을 영원히 남기거나, 신고를 몰아 블라인드할 수 있습니다. 그래서 반응을
익명 ID당 한 번에 더해 IP 해시당 몇 번까지만 셉니다.

- 키: iq:{종류}:{별 ID}:{IP 해시} (원래 IP는 저장하지 않습니다)
- 반응이 실제로 반영됐을 때만 셉니다. 같은 사람이 공감 버튼을 다시 눌러도 줄지 않습니다.
- 키는 reaction_ip_window초 뒤에 사라집니다.
"""

from typing import Literal

import redis.asyncio as redis

from app.core.config import get_settings

Kind = Literal["view", "recommend", "report"]

_RECORD_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return count
"""


def _limit(kind: Kind) -> int:
    settings = get_settings()
    return {
        "view": settings.reaction_ip_limit_view,
        "recommend": settings.reaction_ip_limit_recommend,
        "report": settings.reaction_ip_limit_report,
    }[kind]


def _key(kind: Kind, post_id: str, ip_hash: str) -> str:
    return f"iq:{kind}:{post_id}:{ip_hash}"


async def has_room(redis_client: redis.Redis, kind: Kind, post_id: str, ip_hash: str) -> bool:
    """이 네트워크에서 이 별에 반응을 더 셀 수 있으면 True"""
    limit = _limit(kind)
    if limit <= 0:
        return True
    count = await redis_client.get(_key(kind, post_id, ip_hash))
    return int(count or 0) < limit


async def record(redis_client: redis.Redis, kind: Kind, post_id: str, ip_hash: str) -> None:
    """반응이 반영됐을 때 부릅니다."""
    if _limit(kind) <= 0:
        return
    await redis_client.eval(
        _RECORD_SCRIPT, 1, _key(kind, post_id, ip_hash), get_settings().reaction_ip_window
    )
