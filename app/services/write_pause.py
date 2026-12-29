"""
쓰기 멈춤: 운영자가 정한 날까지 별과 이야기를 새로 쓰지 못하게 합니다.

이미 올라온 글은 그대로 둡니다(지우기는 별마다 따로). 공감·신고·읽기도 그대로 됩니다.

- pause:{ID} 해시: author_id, note, by, created_at, until. 기한이 되면 Redis가 지웁니다.
- pauses:all 정렬 집합: 멈춤 ID → 기한 (관리자 목록)
- pauses:of:{익명 ID} 정렬 집합: 멈춤 ID → 기한 (글을 쓸 때 확인)

멈춤은 글 하나마다 따로 기록하고, 관리자 응답에도 익명 ID를 싣지 않습니다.
가입한 사람은 이어진 익명 ID 가운데 하나라도 멈춰 있으면 쓸 수 없습니다.
"""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Collection, Optional

import redis.asyncio as redis
from fastapi import HTTPException, status

ALL_KEY = "pauses:all"
KST = timezone(timedelta(hours=9))


def _key(pause_id: str) -> str:
    return f"pause:{pause_id}"


def _of_key(anon_id: str) -> str:
    return f"pauses:of:{anon_id}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def create(
    redis_client: redis.Redis, author_id: str, days: int, note: str, by: str
) -> dict:
    now = _now()
    until = now + timedelta(days=days)
    pause_id = f"pause_{secrets.token_hex(6)}"
    record = {"note": note, "by": by, "created_at": now.isoformat(), "until": until.isoformat()}
    seconds = days * 86400
    of_key = _of_key(author_id)
    last = await redis_client.zrange(of_key, -1, -1, withscores=True)
    keep = max(until.timestamp(), last[0][1] if last else 0)
    pipe = redis_client.pipeline(transaction=True)
    pipe.hset(_key(pause_id), mapping={**record, "author_id": author_id})
    pipe.expire(_key(pause_id), seconds)
    pipe.zadd(ALL_KEY, {pause_id: until.timestamp()})
    pipe.zadd(of_key, {pause_id: until.timestamp()})
    pipe.expireat(of_key, int(keep) + 1)
    await pipe.execute()
    return {"id": pause_id, **record}


async def list_all(redis_client: redis.Redis) -> list[dict]:
    """지금 걸려 있는 멈춤 (기한이 가까운 것 먼저). 익명 ID는 빼고 돌려줍니다."""
    await redis_client.zremrangebyscore(ALL_KEY, "-inf", _now().timestamp())
    ids = await redis_client.zrange(ALL_KEY, 0, -1)
    if not ids:
        return []
    pipe = redis_client.pipeline(transaction=False)
    for pause_id in ids:
        pipe.hmget(_key(pause_id), ["note", "by", "created_at", "until"])
    return [
        {"id": pause_id, "note": note or "", "by": by, "created_at": created_at, "until": until}
        for pause_id, (note, by, created_at, until) in zip(ids, await pipe.execute())
        if until
    ]


async def lift(redis_client: redis.Redis, pause_id: str) -> bool:
    """멈춤 하나를 풉니다. 없으면 False."""
    author_id = await redis_client.hget(_key(pause_id), "author_id")
    if not author_id:
        return False
    pipe = redis_client.pipeline(transaction=True)
    pipe.delete(_key(pause_id))
    pipe.zrem(ALL_KEY, pause_id)
    pipe.zrem(_of_key(author_id), pause_id)
    await pipe.execute()
    return True


async def forget(redis_client: redis.Redis, anon_ids: Collection[str]) -> None:
    """탈퇴한 사람의 멈춤 기록을 지웁니다."""
    for anon_id in anon_ids:
        for pause_id in await redis_client.zrange(_of_key(anon_id), 0, -1):
            await lift(redis_client, pause_id)
        await redis_client.delete(_of_key(anon_id))


async def paused_until(
    redis_client: redis.Redis, anon_ids: Collection[str]
) -> Optional[datetime]:
    """이 사람이 언제까지 쓸 수 없는지. 멈춰 있지 않으면 None."""
    if not anon_ids:
        return None
    pipe = redis_client.pipeline(transaction=False)
    for anon_id in anon_ids:
        pipe.zrange(_of_key(anon_id), -1, -1, withscores=True)
    latest = max((found[0][1] for found in await pipe.execute() if found), default=0.0)
    if latest <= _now().timestamp():
        return None
    return datetime.fromtimestamp(latest, timezone.utc)


async def ensure_can_write(redis_client: redis.Redis, anon_ids: Collection[str]) -> None:
    """멈춰 있으면 403으로 거절합니다."""
    until = await paused_until(redis_client, anon_ids)
    if until is None:
        return
    day = until.astimezone(KST)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "WRITING_PAUSED",
            "message": (
                f"이용약관을 어긴 글이 있어서 {day.month}월 {day.day}일 {day.hour}시 "
                f"{day.minute:02d}분까지 새 글을 쓸 수 없어요."
            ),
            "until": until.isoformat(),
        },
    )
