"""
글 숨기기: "이 글 안 보기"

별이나 이야기 하나를 골라 내 화면에서 가립니다. 고른 글 하나에만 적용됩니다.
글을 쓴 사람의 쓰기를 막는 일은 운영자가 합니다(app/services/write_pause.py).

- 숨긴 글은 Redis 정렬 집합 hidden:{익명 ID}에 글 ID로 담고, 점수는 숨긴 시각입니다.
  작성자는 읽지도 저장하지도 않습니다.
- 목록·랭킹·영원히 남는 별·이야기·실시간 스트림에서 숨긴 글을 뺍니다.
  토큰 없이 부르면(웹의 실시간 스트림 등) 거르지 않습니다.
- 마지막으로 숨긴 날부터 1년 동안 보관합니다. MAX_HIDDEN개를 넘으면 오래된 것부터 잊습니다.
- 로그인하면서 기기를 계정에 이으면 그 기기에서 숨긴 글도 계정으로 옮기고(move),
  탈퇴하면 내 목록을 지웁니다(forget).
- API 주소와 응답 모양은 앱과 맞춰 둔 그대로(block, blocked_count)입니다.
"""

import time
from typing import Collection, Optional

import redis.asyncio as redis

HIDDEN_TTL_SECONDS = 365 * 24 * 3600
MAX_HIDDEN = 1000


def _key(anon_id: str) -> str:
    return f"hidden:{anon_id}"


def _old_key(anon_id: str) -> str:
    """예전 방식의 목록. 더는 읽지 않고, 비우기 전까지 탈퇴할 때 함께 지우기만 합니다."""
    return f"blocks:{anon_id}"


async def hidden_items(redis_client: redis.Redis, anon_id: Optional[str]) -> set[str]:
    """이 사용자가 숨긴 별·이야기 ID들. 토큰이 없으면 빈 집합입니다."""
    if not anon_id:
        return set()
    return set(await redis_client.zrange(_key(anon_id), 0, -1))


async def count(redis_client: redis.Redis, anon_id: str) -> int:
    return int(await redis_client.zcard(_key(anon_id)))


async def add(redis_client: redis.Redis, anon_id: str, item_id: str) -> tuple[bool, int]:
    """글 하나를 숨깁니다. (새로 숨겼는지, 지금 몇 개인지)를 돌려줍니다."""
    key = _key(anon_id)
    pipe = redis_client.pipeline(transaction=True)
    pipe.zadd(key, {item_id: time.time()}, nx=True)
    pipe.zremrangebyrank(key, 0, -(MAX_HIDDEN + 1))
    pipe.expire(key, HIDDEN_TTL_SECONDS)
    pipe.zcard(key)
    added, _, _, size = await pipe.execute()
    return bool(added), int(size)


async def clear(redis_client: redis.Redis, anon_id: str) -> int:
    """숨긴 글을 모두 다시 봅니다. 풀린 수를 돌려줍니다."""
    key = _key(anon_id)
    pipe = redis_client.pipeline(transaction=True)
    pipe.zcard(key)
    pipe.delete(key)
    size, _ = await pipe.execute()
    return int(size)


async def move(redis_client: redis.Redis, from_id: str, to_id: str) -> None:
    """기기에서 숨긴 글을 계정의 목록에 합칩니다."""
    source, target = _key(from_id), _key(to_id)
    if source == target:
        return
    pipe = redis_client.pipeline(transaction=True)
    pipe.zunionstore(target, [target, source], aggregate="MAX")
    pipe.zremrangebyrank(target, 0, -(MAX_HIDDEN + 1))
    pipe.delete(source)
    pipe.expire(target, HIDDEN_TTL_SECONDS)
    await pipe.execute()


async def forget(redis_client: redis.Redis, anon_ids: Collection[str]) -> None:
    """탈퇴한 사람이 숨긴 글 목록을 지웁니다. 예전 방식의 목록에 남은 ID도 함께 뺍니다."""
    if not anon_ids:
        return
    for anon_id in anon_ids:
        await redis_client.delete(_key(anon_id), _old_key(anon_id))
    async for key in redis_client.scan_iter(match=_old_key("*"), count=500):
        await redis_client.srem(key, *anon_ids)


def drop_hidden(items: list, hidden: set[str]) -> list:
    """숨긴 글을 뺍니다. items는 id가 있는 dict입니다."""
    return [item for item in items if item["id"] not in hidden] if hidden else items
