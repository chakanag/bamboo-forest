"""
사용자 차단: "이 별을 쓴 사람 글 안 보기"

SalStar는 익명이라 사용자 이름이 없습니다. 그래서 차단은 별 하나를 골라
"이 별을 쓴 사람"을 가리는 식으로 합니다.

- 차단 목록은 Redis 집합 blocks:{익명 ID}에 작성자 익명 ID를 담습니다.
  작성자 ID는 응답에 싣지 않으므로, 누가 누구를 차단했는지는 서버만 압니다.
- 목록·랭킹·영원히 남는 별·실시간 스트림에서 차단한 작성자의 별을 뺍니다.
  토큰 없이 부르면(웹의 실시간 스트림 등) 거르지 않습니다.
- 차단 목록은 마지막 차단부터 1년 동안 보관하고, 한 사람이 담을 수 있는 수에 상한이 있습니다.
- 앱 스토어(Apple 1.2)가 사용자 생성 콘텐츠 앱에 요구하는 "사용자 차단" 기능입니다.
"""

from typing import Iterable, Optional

import redis.asyncio as redis

from app.services.star_store import StarStore

BLOCK_TTL_SECONDS = 365 * 24 * 3600
MAX_BLOCKS = 1000


def _key(anon_id: str) -> str:
    return f"blocks:{anon_id}"


def _post_key(post_id: str) -> str:
    return f"post:{post_id}"


async def blocked_authors(redis_client: redis.Redis, anon_id: Optional[str]) -> set[str]:
    """이 사용자가 차단한 작성자 ID들. 토큰이 없으면 빈 집합입니다."""
    if not anon_id:
        return set()
    return set(await redis_client.smembers(_key(anon_id)))


async def count(redis_client: redis.Redis, anon_id: str) -> int:
    return int(await redis_client.scard(_key(anon_id)))


async def add(redis_client: redis.Redis, anon_id: str, author_id: str) -> tuple[bool, int]:
    """작성자를 차단 목록에 넣습니다. (새로 넣었는지, 지금 몇 명인지)를 돌려줍니다."""
    key = _key(anon_id)
    pipe = redis_client.pipeline(transaction=True)
    pipe.sadd(key, author_id)
    pipe.expire(key, BLOCK_TTL_SECONDS)
    pipe.scard(key)
    added, _, size = await pipe.execute()
    return bool(added), int(size)


async def clear(redis_client: redis.Redis, anon_id: str) -> int:
    """차단을 모두 풉니다. 풀린 수를 돌려줍니다."""
    key = _key(anon_id)
    pipe = redis_client.pipeline(transaction=True)
    pipe.scard(key)
    pipe.delete(key)
    size, _ = await pipe.execute()
    return int(size)


async def author_of(
    redis_client: redis.Redis, store: StarStore, post_id: str
) -> Optional[str]:
    """별의 작성자 익명 ID. 별이 없거나 작성자가 기록되지 않았으면 None입니다."""
    author = await redis_client.hget(_post_key(post_id), "author_id")
    if author:
        return author
    star = await store.get_star(post_id)
    if star and star.get("author_id"):
        return str(star["author_id"])
    return None


async def live_authors(redis_client: redis.Redis, post_ids: Iterable[str]) -> dict[str, str]:
    """살아 있는 별들의 작성자를 한 번의 왕복으로 읽습니다."""
    ids = list(post_ids)
    if not ids:
        return {}
    pipe = redis_client.pipeline(transaction=False)
    for post_id in ids:
        pipe.hget(_post_key(post_id), "author_id")
    authors = await pipe.execute()
    return {post_id: author for post_id, author in zip(ids, authors) if author}


def drop_blocked(posts: list, authors: dict[str, str], blocked: set[str]) -> list:
    """차단한 작성자의 별을 뺍니다. posts는 dict나 id 속성이 있는 객체입니다."""
    if not blocked:
        return posts

    def _id(post) -> str:
        return post["id"] if isinstance(post, dict) else post.id

    return [p for p in posts if authors.get(_id(p)) not in blocked]
