"""
내 별 모아 보기와 탈퇴한 사람의 흔적 지우기

작성자는 별·이야기에 익명 ID로만 적혀 있습니다. 살아 있는 별은 Redis에서 하나씩 살펴보고
(따로 색인을 두면 누가 무엇을 썼는지 모아 둔 자료가 하나 더 생깁니다), 영원히 남는 별은
저장소에서 작성자로 찾습니다.

탈퇴하면:
- 별 지우기를 골랐으면 띄운 별(그 별에 달린 이야기 포함)과 쓴 이야기를 모두 지웁니다.
- 별 남기기를 골랐으면 글은 남기고 작성자 기록만 지웁니다. 누가 썼는지 다시 알 수 없습니다.
- 둘 다 공감·신고·조회 기록과 행성계 잇기 기록에서 익명 ID를 지웁니다. 숫자는 그대로입니다.
- 둘 다 내가 숨긴 글 목록과 쓰기 멈춤 기록을 지웁니다.

탈퇴 순간 저장소로 옮겨지고 있던 별은 놓칠 수 있어서, 할 일(account_erasures)을 남겨 두고
정리 주기에 한 번 더 지운 뒤 끝냅니다. 서버가 도중에 꺼져도 다시 켜지면 이어서 지웁니다.
"""

import json
from typing import Collection

import redis.asyncio as redis
from loguru import logger

from app.services import block_store, events, star_systems, write_pause
from app.services.account_store import SqliteAccountStore
from app.services.lifecycle import migrate_promoted, star_to_post
from app.services.redis_service import (
    ACTIVE_KEY,
    RedisService,
    _acts_key,
    _post_key,
    _replies_key,
)
from app.services.star_store import StarStore

_BATCH = 200
MY_LIST_LIMIT = 200
# 탈퇴 처리 뒤 이만큼 지나면, 옮겨지던 별까지 다 자리를 잡았다고 보고 마지막으로 지웁니다.
_SETTLE_SECONDS = 30

# 키나 필드가 아직 있을 때만 고칩니다 (만료된 별에 쓰면 TTL 없는 유령 키가 생김).
_SET_IF_FIELD_EXISTS = """
if redis.call('HEXISTS', KEYS[1], ARGV[1]) == 0 then
    return 0
end
redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
return 1
"""


async def _live_ids(redis_client: redis.Redis) -> list[str]:
    return await redis_client.zrevrange(ACTIVE_KEY, 0, -1)


async def _authors(redis_client: redis.Redis, post_ids: list[str]) -> list[tuple[str, str, int]]:
    """(별 ID, 작성자, 이야기 수)"""
    pipe = redis_client.pipeline(transaction=False)
    for post_id in post_ids:
        pipe.hmget(_post_key(post_id), "author_id", "planets")
    return [
        (post_id, author or "", int(planets or 0))
        for post_id, (author, planets) in zip(post_ids, await pipe.execute())
    ]


async def my_stars(
    redis_client: redis.Redis, store: StarStore, anon_ids: Collection[str]
) -> tuple[list[dict], list[dict]]:
    """
    이 익명 ID들이 띄운 별(응답 모양)과 쓴 이야기. 살아 있는 것 먼저, 각각 최신순입니다.
    이야기는 {"reply": 이야기, "star": 부모 별(응답 모양)}입니다.
    """
    redis_service = RedisService(redis_client)
    mine: list[str] = []
    stories: list[tuple[dict, str]] = []
    ids = await _live_ids(redis_client)
    for start in range(0, len(ids), _BATCH):
        for post_id, author, planets in await _authors(redis_client, ids[start : start + _BATCH]):
            if author in anon_ids:
                mine.append(post_id)
            if planets:
                for reply in await star_systems.list_live_replies(redis_client, post_id):
                    if reply["author_id"] in anon_ids:
                        stories.append((reply, post_id))
    stories.sort(key=lambda s: s[0].get("created_at") or "", reverse=True)

    stars = await redis_service.get_posts(mine)
    known = {s["id"] for s in stars}
    stars += [
        star_to_post(s)
        for s in await store.list_by_authors(anon_ids, MY_LIST_LIMIT)
        if s["id"] not in known
    ]
    seen = {reply["id"] for reply, _ in stories}
    stories += [
        (reply, reply["star_id"])
        for reply in await store.list_replies_by_authors(anon_ids, MY_LIST_LIMIT)
        if reply["id"] not in seen
    ]

    parents: dict[str, dict] = {s["id"]: s for s in stars}
    out = []
    for reply, star_id in stories[:MY_LIST_LIMIT]:
        if star_id not in parents:
            star = await star_systems.find_star(redis_service, store, star_id)
            if star is None:  # 읽는 사이에 사라진 별
                continue
            parents[star_id] = star
        out.append({"reply": reply, "star": parents[star_id]})
    return stars, out


async def _delete_star(redis_client: redis.Redis, store: StarStore, star_id: str) -> None:
    await RedisService(redis_client).remove_post(star_id)
    await store.delete_star(star_id)
    await star_systems.remove_links_of(redis_client, star_id)
    await events.publish(redis_client, events.STAR_FADED, {"id": star_id})


async def _delete_reply(
    redis_client: redis.Redis, store: StarStore, star_id: str, reply_id: str
) -> None:
    if not await star_systems.delete_live_reply(redis_client, star_id, reply_id):
        await store.delete_reply(star_id, reply_id)
    await events.publish(redis_client, events.REPLY_BLINDED, {"id": reply_id, "star_id": star_id})
    star = await star_systems.find_star(RedisService(redis_client), store, star_id)
    if star is not None:
        await events.publish(
            redis_client, events.STAR_UPDATED, {"id": star_id, "planets": star["planets"]}
        )


async def _erase_live(
    redis_client: redis.Redis, store: StarStore, anon_ids: set[str], delete_stars: bool
) -> None:
    ids = await _live_ids(redis_client)
    for start in range(0, len(ids), _BATCH):
        for post_id, author, planets in await _authors(redis_client, ids[start : start + _BATCH]):
            if author in anon_ids:
                if delete_stars:
                    await _delete_star(redis_client, store, post_id)
                    continue
                await redis_client.eval(
                    _SET_IF_FIELD_EXISTS, 1, _post_key(post_id), "author_id", ""
                )
            if planets:
                for reply in await star_systems.list_live_replies(redis_client, post_id):
                    if reply["author_id"] not in anon_ids:
                        continue
                    if delete_stars:
                        await _delete_reply(redis_client, store, post_id, reply["id"])
                        continue
                    body = json.dumps(
                        {
                            "id": reply["id"],
                            "content": reply["content"],
                            "author_id": "",
                            "created_at": reply["created_at"],
                        },
                        ensure_ascii=False,
                    )
                    await redis_client.eval(
                        _SET_IF_FIELD_EXISTS, 1, _replies_key(post_id), reply["id"], body
                    )
            # 반응 기록 필드는 모두 "...:{익명 ID}"로 끝납니다.
            fields = await redis_client.hkeys(_acts_key(post_id))
            gone = [f for f in fields if f.rpartition(":")[2] in anon_ids]
            if gone:
                await redis_client.hdel(_acts_key(post_id), *gone)


async def _forget_links(redis_client: redis.Redis, anon_ids: set[str]) -> None:
    for pair in await redis_client.smembers(star_systems.LINKS_ALL_KEY):
        key = star_systems._link_key(pair)
        by, accepted_by = await redis_client.hmget(key, "by", "accepted_by")
        gone = [
            name for name, who in (("by", by), ("accepted_by", accepted_by)) if who in anon_ids
        ]
        if gone:
            await redis_client.hdel(key, *gone)


async def erase(
    redis_client: redis.Redis, store: StarStore, anon_ids: Collection[str], delete_stars: bool
) -> None:
    """익명 ID들의 별과 기록을 지웁니다. 여러 번 불러도 결과가 같습니다."""
    ids = set(anon_ids)
    if not ids:
        return
    await migrate_promoted(RedisService(redis_client), store)
    await _erase_live(redis_client, store, ids, delete_stars)
    if delete_stars:
        while stars := await store.list_by_authors(ids, _BATCH):
            for star in stars:
                await _delete_star(redis_client, store, star["id"])
        while replies := await store.list_replies_by_authors(ids, _BATCH):
            for reply in replies:
                await _delete_reply(redis_client, store, reply["star_id"], reply["id"])
    await store.forget_people(ids)
    await _forget_links(redis_client, ids)
    await block_store.forget(redis_client, ids)
    await write_pause.forget(redis_client, ids)
    await events.publish(redis_client, events.COSMOS_UPDATED, {})


async def finish_pending(
    redis_client: redis.Redis, store: StarStore, accounts: SqliteAccountStore
) -> int:
    """탈퇴 처리의 마지막 지우기. 끝낸 익명 ID 수를 돌려줍니다."""
    pending = await accounts.pending_erasures(_SETTLE_SECONDS)
    for delete_stars in (True, False):
        ids = [anon_id for anon_id, wants in pending if wants is delete_stars]
        if ids:
            await erase(redis_client, store, ids, delete_stars)
            await accounts.finish_erasures(ids)
    if pending:
        logger.info(f"탈퇴한 사람의 흔적 지우기 완료: 익명 ID {len(pending)}개")
    return len(pending)
