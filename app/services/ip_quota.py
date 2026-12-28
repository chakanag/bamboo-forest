"""
같은 네트워크(IP)에서 한 별에 반영하는 반응 수 상한

익명 토큰은 가입 없이 받을 수 있어서, 한 사람이 토큰을 여러 개 받아 같은 별에 공감을
몰아주면 별을 영원히 남기거나, 신고를 몰아 블라인드할 수 있습니다. 그래서 반응을
익명 ID당 한 번에 더해 IP 해시당 몇 번까지만 셉니다.

- 키: iq:{종류}:{별 ID}:{IP 해시} (원래 IP는 저장하지 않습니다)
- 반영하기 전에 한 자리를 먼저 잡고(take), 반영되지 않았으면 돌려줍니다(give_back). 확인과
  세기를 한 번에 해서, 동시에 여러 요청이 와도 상한을 넘지 않습니다.
- 이야기(행성)의 공감·신고는 이야기마다, 이야기로 부모 별을 밝히는 점수는 별마다 셉니다.
- 키는 reaction_ip_window초 뒤에 사라집니다.
"""

from typing import Literal

import redis.asyncio as redis

from app.core.config import get_settings

Kind = Literal["view", "recommend", "report", "reply", "reply-like"]

_TAKE_SCRIPT = """
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
if count >= tonumber(ARGV[2]) then
    return 0
end
redis.call('INCR', KEYS[1])
if count == 0 or redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return 1
"""

_GIVE_BACK_SCRIPT = """
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
if count > 1 then
    redis.call('DECR', KEYS[1])
elseif count == 1 then
    redis.call('DEL', KEYS[1])
end
return 1
"""


def _limit(kind: Kind) -> int:
    settings = get_settings()
    return {
        "view": settings.reaction_ip_limit_view,
        "recommend": settings.reaction_ip_limit_recommend,
        "report": settings.reaction_ip_limit_report,
        "reply": settings.reaction_ip_limit_reply,
        "reply-like": settings.reaction_ip_limit_recommend,
    }[kind]


def _key(kind: Kind, target_id: str, ip_hash: str) -> str:
    return f"iq:{kind}:{target_id}:{ip_hash}"


async def take(redis_client: redis.Redis, kind: Kind, target_id: str, ip_hash: str) -> bool:
    """이 네트워크 몫에서 한 자리를 잡습니다. 다 찼으면 False이고 아무것도 바꾸지 않습니다."""
    limit = _limit(kind)
    if limit <= 0:
        return True
    taken = await redis_client.eval(
        _TAKE_SCRIPT,
        1,
        _key(kind, target_id, ip_hash),
        get_settings().reaction_ip_window,
        limit,
    )
    return bool(int(taken))


async def give_back(redis_client: redis.Redis, kind: Kind, target_id: str, ip_hash: str) -> None:
    """잡은 자리를 쓰지 않았을 때(이미 한 반응, 없는 별 등) 돌려줍니다."""
    if _limit(kind) <= 0:
        return
    await redis_client.eval(_GIVE_BACK_SCRIPT, 1, _key(kind, target_id, ip_hash))
