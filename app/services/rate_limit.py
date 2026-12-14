"""
속도 제한

Redis 고정 창(fixed window) 카운터입니다. 창이 처음 열릴 때 만료 시간을 걸고,
요청마다 1씩 올려 한도를 넘으면 거절합니다.
"""

from dataclasses import dataclass

import redis.asyncio as redis
from fastapi import HTTPException, status

# KEYS[1] = 카운터 키, ARGV[1] = 창 길이(초)
_HIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
    ttl = tonumber(ARGV[1])
end
return {count, ttl}
"""


@dataclass(frozen=True)
class Rule:
    """한 가지 한도: bucket(무엇을), subject(누가), limit(몇 번), window(몇 초에)"""

    bucket: str
    subject: str
    limit: int
    window: int

    @property
    def key(self) -> str:
        return f"rl:{self.bucket}:{self.subject}"


async def enforce(redis_client: redis.Redis, *rules: Rule) -> None:
    """규칙을 모두 확인하고, 하나라도 넘으면 429를 냅니다. limit 0은 끈 규칙입니다."""
    retry_after = 0
    for rule in rules:
        if rule.limit <= 0:
            continue
        count, ttl = await redis_client.eval(_HIT_SCRIPT, 1, rule.key, rule.window)
        if int(count) > rule.limit:
            retry_after = max(retry_after, int(ttl), 1)

    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="요청이 너무 많아요. 잠시 후 다시 시도해 주세요.",
            headers={"Retry-After": str(retry_after)},
        )
