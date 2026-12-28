"""
행성계·은하: 별에 이어 쓴 이야기(행성)와 행성계 사이의 선 (서로 허락)
- 이야기가 system_min_planets개 이상인 별이 행성계입니다.
- 별지기: 별을 띄운 사람과, 공감을 가장 많이 받은 이야기 system_keeper_replies개를 쓴 사람.
  익명이라 별지기인지는 요청한 익명 ID로만 압니다.
- 별지기가 다른 행성계에 잇기를 요청하고(requested), 그쪽 별지기가 받아들이면(또는 그쪽에서도
  요청하면) 선이 생깁니다(linked). 어느 쪽 별지기든 요청을 거절·취소하거나 선을 끊을 수 있습니다.
- link:{a}|{b} 해시(state, from, to, by, at), links:all 집합(모든 쌍), links:of:{별 ID} 집합.
  선에는 TTL이 없고(AOF로 남음), 읽을 때 두 별이 아직 있고 행성계인지 다시 봅니다.
  별이 사라지거나 가려지거나 지워지면 그 별의 선과 요청을 지웁니다.
- 이어진 행성계가 galaxy_min_systems개 이상이면 은하입니다.
- 잇기 추천: 별과 이야기 글의 두 글자 묶음(바이그램)이 많이 겹치는 행성계를 먼저 보여 줍니다.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Collection, Literal, Optional

import redis.asyncio as redis
from loguru import logger

from app.core.config import get_settings
from app.services.redis_service import (
    EXPIRING_KEY,
    PROMOTE_KEY,
    RedisService,
    _acts_key,
    _post_key,
    _replies_key,
)
from app.services.star_store import StarStore

LINKS_ALL_KEY = "links:all"

# 스크립트 결과 코드 (redis_service와 같은 뜻에 하나를 더합니다)
NOT_FOUND = 0
OK = 1
DUPLICATE = 2
PENDING_PERMANENT = 3
FULL = 4  # 이야기 수 또는 선 수 상한
ALREADY_REQUESTED = 5  # 같은 쪽에서 이미 요청함
REQUESTED = 6  # 요청을 남김
BLINDED = -1


def new_reply_id() -> str:
    return f"reply_{uuid.uuid4().hex[:12]}"


def pair_of(a: str, b: str) -> str:
    """두 별 ID를 순서 없는 쌍 이름으로 만듭니다."""
    x, y = sorted((a, b))
    return f"{x}|{y}"


def _link_key(pair: str) -> str:
    return f"link:{pair}"


def _links_of_key(star_id: str) -> str:
    return f"links:of:{star_id}"


def _now_ts() -> float:
    return datetime.now(timezone.utc).timestamp()


# 공통 앞부분: 부모 별 상태를 읽고, 점수를 더하는 함수를 둡니다.
# KEYS: 1 별, 2 반응 기록, 3 이야기, 4 만료 인덱스, 5 승격 대기열
# ARGV: 1 별 ID, 2 현재 시각, 3 점수, 4 점당 초, 5 최대 남은 수명, 6 영구 기준 점수
_PRELUDE = """
local key = KEYS[1]
if redis.call('EXISTS', key) == 0 then
    return {0}
end
local status = redis.call('HGET', key, 'status')
local ttl = redis.call('TTL', key)
local score = tonumber(redis.call('HGET', key, 'score') or '0')
local planets = tonumber(redis.call('HGET', key, 'planets') or '0')
local now = tonumber(ARGV[2])
local promoted = 0
local awarded = 0

local function add_points(points)
    if points <= 0 then
        return
    end
    score = redis.call('HINCRBY', key, 'score', points)
    if score >= tonumber(ARGV[6]) then
        -- 영원히 남는 별: TTL을 풀고 저장소로 옮길 대기열에 넣습니다 (이야기도 함께).
        redis.call('HSET', key, 'status', 'permanent')
        redis.call('PERSIST', key)
        redis.call('PERSIST', KEYS[2])
        redis.call('PERSIST', KEYS[3])
        redis.call('ZREM', KEYS[4], ARGV[1])
        redis.call('ZADD', KEYS[5], now, ARGV[1])
        status = 'permanent'
        ttl = -1
        promoted = 1
        return
    end
    local new_ttl = math.min(ttl + points * tonumber(ARGV[4]), tonumber(ARGV[5]))
    if new_ttl > ttl then
        redis.call('EXPIRE', key, new_ttl)
        ttl = new_ttl
        redis.call('ZADD', KEYS[4], now + ttl, ARGV[1])
    end
end

local function follow_star()
    -- 반응 기록과 이야기는 별과 함께 사라집니다.
    if ttl > 0 then
        redis.call('EXPIRE', KEYS[2], ttl)
        redis.call('EXPIRE', KEYS[3], ttl)
    end
end
"""

# 이야기 쓰기. ARGV: 7 이야기 ID, 8 내용 JSON, 9 점수 기록 필드(p:+익명 ID), 10 최대 이야기 수
# 반환: {code, planets, ttl, score, promoted, awarded}
_CREATE_REPLY_SCRIPT = (
    _PRELUDE
    + """
if status == 'permanent' then
    return {3, planets, ttl, score, 0}
end
if status == 'blinded' then
    return {-1, planets, ttl, score, 0}
end
if planets >= tonumber(ARGV[10]) then
    return {4, planets, ttl, score, 0}
end
local rid = ARGV[7]
redis.call('HSET', KEYS[3], rid, ARGV[8], rid .. ':r', 0, rid .. ':x', 0, rid .. ':s', 'active')
planets = redis.call('HINCRBY', key, 'planets', 1)
if tonumber(ARGV[3]) > 0 and redis.call('HSETNX', KEYS[2], ARGV[9], ARGV[2]) == 1 then
    add_points(tonumber(ARGV[3]))
    awarded = 1
end
follow_star()
return {1, planets, ttl, score, promoted, awarded}
"""
)

# 이야기 공감·신고. ARGV: 7 이야기 ID, 8 종류(r/x), 9 익명 ID, 10 가림 기준,
#                         11 이야기 공감 점수 기록 필드(q:+익명 ID)
# 반환: {code, recommendations, reports, status, newly_blinded, ttl, score, promoted, awarded}
_REACT_REPLY_SCRIPT = (
    _PRELUDE
    + """
local rid = ARGV[7]
if status == 'permanent' then
    return {3, 0, 0, '', 0, ttl, score, 0}
end
if redis.call('HEXISTS', KEYS[3], rid) == 0 then
    return {0, 0, 0, '', 0, ttl, score, 0}
end
local rstatus = redis.call('HGET', KEYS[3], rid .. ':s') or 'active'
local recs = tonumber(redis.call('HGET', KEYS[3], rid .. ':r') or '0')
local reps = tonumber(redis.call('HGET', KEYS[3], rid .. ':x') or '0')
local newly = 0
if ARGV[8] == 'r' then
    if rstatus == 'blinded' or status == 'blinded' then
        return {-1, recs, reps, rstatus, 0, ttl, score, 0}
    end
    if redis.call('HSETNX', KEYS[2], 'rr:' .. rid .. ':' .. ARGV[9], ARGV[2]) == 0 then
        return {2, recs, reps, rstatus, 0, ttl, score, 0}
    end
    recs = redis.call('HINCRBY', KEYS[3], rid .. ':r', 1)
    if tonumber(ARGV[3]) > 0 and redis.call('HSETNX', KEYS[2], ARGV[11], ARGV[2]) == 1 then
        add_points(tonumber(ARGV[3]))
        awarded = 1
    end
else
    if redis.call('HSETNX', KEYS[2], 'rx:' .. rid .. ':' .. ARGV[9], ARGV[2]) == 0 then
        return {2, recs, reps, rstatus, 0, ttl, score, 0}
    end
    reps = redis.call('HINCRBY', KEYS[3], rid .. ':x', 1)
    if reps >= tonumber(ARGV[10]) and rstatus ~= 'blinded' then
        redis.call('HSET', KEYS[3], rid .. ':s', 'blinded')
        rstatus = 'blinded'
        newly = 1
    end
end
follow_star()
return {1, recs, reps, rstatus, newly, ttl, score, promoted, awarded}
"""
)

# 이야기 지우기(관리자). ARGV: 1 이야기 ID / 반환: 1 지움, 0 없음
_DELETE_REPLY_SCRIPT = """
local rid = ARGV[1]
if redis.call('HEXISTS', KEYS[2], rid) == 0 then
    return 0
end
redis.call('HDEL', KEYS[2], rid, rid .. ':r', rid .. ':x', rid .. ':s')
if redis.call('EXISTS', KEYS[1]) == 1 then
    local planets = tonumber(redis.call('HGET', KEYS[1], 'planets') or '0')
    if planets > 0 then
        redis.call('HINCRBY', KEYS[1], 'planets', -1)
    end
end
return 1
"""

# 잇기 요청. KEYS: 1 선, 2 모든 쌍, 3 요청한 별의 선, 4 받는 별의 선
# ARGV: 1 요청한 별, 2 받는 별, 3 요청한 익명 ID, 4 현재 시각, 5 쌍 이름, 6 별 하나의 선 상한
# 반환: OK(맞요청이라 바로 이어짐), DUPLICATE(이미 이어짐), ALREADY_REQUESTED, FULL, REQUESTED
_REQUEST_LINK_SCRIPT = """
local state = redis.call('HGET', KEYS[1], 'state')
if state == 'linked' then
    return 2
end
if state == 'requested' then
    if redis.call('HGET', KEYS[1], 'from') == ARGV[1] then
        return 5
    end
    redis.call('HSET', KEYS[1], 'state', 'linked', 'at', ARGV[4], 'accepted_by', ARGV[3])
    return 1
end
local limit = tonumber(ARGV[6])
if redis.call('SCARD', KEYS[3]) >= limit or redis.call('SCARD', KEYS[4]) >= limit then
    return 4
end
redis.call('HSET', KEYS[1], 'state', 'requested', 'from', ARGV[1], 'to', ARGV[2],
           'by', ARGV[3], 'at', ARGV[4])
redis.call('SADD', KEYS[2], ARGV[5])
redis.call('SADD', KEYS[3], ARGV[5])
redis.call('SADD', KEYS[4], ARGV[5])
return 6
"""

# 요청 받아들이기. KEYS: 1 선 / ARGV: 1 받는 별, 2 익명 ID, 3 현재 시각
# 반환: OK(이어짐), DUPLICATE(이미 이어짐), NOT_FOUND(받은 요청 없음)
_ACCEPT_LINK_SCRIPT = """
local state = redis.call('HGET', KEYS[1], 'state')
if state == 'linked' then
    return 2
end
if state == 'requested' and redis.call('HGET', KEYS[1], 'to') == ARGV[1] then
    redis.call('HSET', KEYS[1], 'state', 'linked', 'at', ARGV[3], 'accepted_by', ARGV[2])
    return 1
end
return 0
"""


@dataclass
class LinkInfo:
    """이 별에서 본 다른 행성계와의 선"""

    other: str
    state: Literal["linked", "outgoing", "incoming"]
    at: float


@dataclass
class ReplyCreated:
    code: int
    planets: int = 0
    ttl: int = 0
    score: int = 0
    promoted: bool = False
    awarded: bool = False  # 이번에 부모 별의 점수가 올랐는지


@dataclass
class ReplyReacted:
    code: int
    recommendations: int = 0
    reports: int = 0
    status: str = ""
    newly_blinded: bool = False
    ttl: int = 0
    score: int = 0
    promoted: bool = False
    awarded: bool = False  # 이번에 부모 별의 점수가 올랐는지


def _keys(post_id: str) -> list[str]:
    return [_post_key(post_id), _acts_key(post_id), _replies_key(post_id), EXPIRING_KEY, PROMOTE_KEY]


def _common_args(post_id: str, points: int) -> list:
    s = get_settings()
    return [
        post_id,
        _now_ts(),
        points,
        s.star_seconds_per_point,
        s.star_max_ttl,
        s.star_permanent_score,
    ]


def reply_record(star_id: str, content: str, author_id: str) -> dict:
    """새 이야기 레코드 (저장용. author_id는 응답에 싣지 않습니다)"""
    return {
        "id": new_reply_id(),
        "star_id": star_id,
        "content": content,
        "author_id": author_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def to_reply_response(reply: dict) -> dict:
    """저장된 이야기를 응답 모양으로 바꿉니다. 가려진 이야기는 본문을 싣지 않습니다."""
    status = reply.get("status") or "active"
    return {
        "id": reply["id"],
        "star_id": reply["star_id"],
        "content": "" if status == "blinded" else reply.get("content", ""),
        "created_at": reply["created_at"],
        "recommendations": int(reply.get("recommendations") or 0),
        "reports": int(reply.get("reports") or 0),
        "status": status,
    }


async def create_reply(
    redis_client: redis.Redis, reply: dict, give_points: bool = True
) -> ReplyCreated:
    """살아 있는 별에 이야기를 더합니다. give_points가 False면 별의 점수는 올리지 않습니다."""
    s = get_settings()
    body = json.dumps(
        {k: reply[k] for k in ("id", "content", "author_id", "created_at")}, ensure_ascii=False
    )
    raw = await redis_client.eval(
        _CREATE_REPLY_SCRIPT,
        5,
        *_keys(reply["star_id"]),
        *_common_args(reply["star_id"], s.star_reply_points if give_points else 0),
        reply["id"],
        body,
        "p:" + (reply.get("author_id") or ""),
        s.reply_max_per_star,
    )
    if int(raw[0]) == NOT_FOUND:
        return ReplyCreated(NOT_FOUND)
    code, planets, ttl, score, promoted = (int(v) for v in raw[:5])
    awarded = len(raw) > 5 and bool(int(raw[5]))
    return ReplyCreated(code, planets, ttl, score, bool(promoted), awarded)


async def react_reply(
    redis_client: redis.Redis,
    star_id: str,
    reply_id: str,
    anon_id: str,
    kind: Literal["recommend", "report"],
    give_points: bool = True,
) -> ReplyReacted:
    """살아 있는 별의 이야기에 공감·신고합니다 (익명 ID당 한 번)."""
    s = get_settings()
    raw = await redis_client.eval(
        _REACT_REPLY_SCRIPT,
        5,
        *_keys(star_id),
        *_common_args(star_id, s.star_reply_like_points if give_points else 0),
        reply_id,
        "r" if kind == "recommend" else "x",
        anon_id,
        s.report_blind_threshold,
        "q:" + anon_id,
    )
    if int(raw[0]) == NOT_FOUND and len(raw) == 1:
        return ReplyReacted(NOT_FOUND)
    code, recs, reps, status, newly, ttl, score, promoted = raw[:8]
    return ReplyReacted(
        int(code),
        int(recs),
        int(reps),
        str(status or ""),
        bool(int(newly)),
        int(ttl),
        int(score),
        bool(int(promoted)),
        len(raw) > 8 and bool(int(raw[8])),
    )


def _parse_replies(star_id: str, data: dict) -> list[dict]:
    replies: list[dict] = []
    for field, value in data.items():
        if ":" in field:
            continue
        try:
            body = json.loads(value)
        except (TypeError, ValueError):
            logger.warning(f"이야기 데이터를 읽지 못함: {star_id}/{field}")
            continue
        if not isinstance(body, dict):  # 이야기가 아닌 필드
            continue
        replies.append(
            {
                "id": field,
                "star_id": star_id,
                "content": body.get("content", ""),
                "author_id": body.get("author_id") or None,
                "created_at": body.get("created_at"),
                "recommendations": int(data.get(f"{field}:r") or 0),
                "reports": int(data.get(f"{field}:x") or 0),
                "status": data.get(f"{field}:s") or "active",
            }
        )
    replies.sort(key=lambda r: (r.get("created_at") or "", r["id"]))
    return replies


async def list_live_replies(redis_client: redis.Redis, star_id: str) -> list[dict]:
    """살아 있는 별의 이야기 (쓴 순서, 가려진 이야기 포함)"""
    return _parse_replies(star_id, await redis_client.hgetall(_replies_key(star_id)))


async def load_replies_for_promotion(
    redis_client: redis.Redis, star_id: str
) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """승격된 별의 이야기와 이야기 반응(이야기 ID, 익명 ID, 종류)을 읽습니다."""
    pipe = redis_client.pipeline(transaction=True)
    pipe.hgetall(_replies_key(star_id))
    pipe.hgetall(_acts_key(star_id))
    data, acts = await pipe.execute()
    replies = []
    for r in _parse_replies(star_id, data or {}):
        r["status"] = "blinded" if r["status"] == "blinded" else "permanent"
        replies.append(r)
    known = {r["id"] for r in replies}
    reactions: list[tuple[str, str, str]] = []
    for field in acts or {}:
        prefix, _, rest = field.partition(":")
        if prefix not in ("rr", "rx"):
            continue
        reply_id, _, anon_id = rest.partition(":")
        if reply_id in known and anon_id:
            reactions.append((reply_id, anon_id, "recommend" if prefix == "rr" else "report"))
    return replies, reactions


async def delete_live_reply(redis_client: redis.Redis, star_id: str, reply_id: str) -> bool:
    removed = await redis_client.eval(
        _DELETE_REPLY_SCRIPT, 2, _post_key(star_id), _replies_key(star_id), reply_id
    )
    return bool(int(removed))


# ---- 행성계 사이의 선 ----


def _link_keys(a: str, b: str) -> tuple[str, list[str]]:
    pair = pair_of(a, b)
    return pair, [_link_key(pair), LINKS_ALL_KEY, _links_of_key(a), _links_of_key(b)]


async def request_link(
    redis_client: redis.Redis, from_id: str, to_id: str, anon_id: str
) -> int:
    """from_id 행성계의 별지기가 to_id 행성계에 잇기를 요청합니다."""
    pair, keys = _link_keys(from_id, to_id)
    code = await redis_client.eval(
        _REQUEST_LINK_SCRIPT,
        4,
        *keys,
        from_id,
        to_id,
        anon_id,
        _now_ts(),
        pair,
        get_settings().galaxy_max_links_per_star,
    )
    return int(code)


async def accept_link(redis_client: redis.Redis, me: str, other: str, anon_id: str) -> int:
    """me 행성계의 별지기가 other에서 온 요청을 받아들입니다."""
    code = await redis_client.eval(
        _ACCEPT_LINK_SCRIPT, 1, _link_key(pair_of(me, other)), me, anon_id, _now_ts()
    )
    return int(code)


async def remove_link(redis_client: redis.Redis, a: str, b: str) -> Optional[str]:
    """두 행성계 사이의 선이나 요청을 지웁니다. 지운 것의 상태(linked/requested)를 돌려줍니다."""
    pair, _ = _link_keys(a, b)
    state = await redis_client.hget(_link_key(pair), "state")
    if not state:
        return None
    pipe = redis_client.pipeline(transaction=True)
    pipe.delete(_link_key(pair))
    pipe.srem(LINKS_ALL_KEY, pair)
    pipe.srem(_links_of_key(a), pair)
    pipe.srem(_links_of_key(b), pair)
    await pipe.execute()
    return state


async def links_of(redis_client: redis.Redis, star_id: str) -> list[LinkInfo]:
    """이 별에 걸린 선과 요청 (최근 것 먼저)"""
    pairs = sorted(await redis_client.smembers(_links_of_key(star_id)))
    if not pairs:
        return []
    pipe = redis_client.pipeline(transaction=False)
    for pair in pairs:
        pipe.hgetall(_link_key(pair))
    infos: list[LinkInfo] = []
    for pair, data in zip(pairs, await pipe.execute()):
        if not data:
            continue
        a, b = pair.split("|")
        other = b if a == star_id else a
        if data.get("state") == "linked":
            state = "linked"
        else:
            state = "outgoing" if data.get("from") == star_id else "incoming"
        infos.append(LinkInfo(other, state, float(data.get("at") or 0)))
    infos.sort(key=lambda i: -i.at)
    return infos


async def star_author(
    redis_client: redis.Redis, store: StarStore, star_id: str
) -> tuple[Optional[str], list[dict]]:
    """별을 띄운 익명 ID와 이야기 목록 (살아 있는 별은 Redis, 영원히 남는 별은 저장소)"""
    pipe = redis_client.pipeline(transaction=False)
    pipe.hget(_post_key(star_id), "author_id")
    pipe.hget(_post_key(star_id), "status")
    author, status = await pipe.execute()
    if status and status != "permanent":
        return author or None, await list_live_replies(redis_client, star_id)
    star = await store.get_star(star_id)
    if star is None:
        return author or None, await list_live_replies(redis_client, star_id)
    return star.get("author_id") or None, await store.list_replies(star_id)


def keepers_from(author_id: Optional[str], replies: list[dict]) -> set[str]:
    """별지기: 별을 띄운 사람 + 공감을 가장 많이 받은 이야기 몇 개를 쓴 사람"""
    n = max(0, get_settings().system_keeper_replies)
    liked = [
        r
        for r in replies
        if int(r.get("recommendations") or 0) > 0 and r.get("status") != "blinded"
    ]
    liked.sort(key=lambda r: (-int(r.get("recommendations") or 0), r.get("created_at") or ""))
    keepers = {r["author_id"] for r in liked[:n] if r.get("author_id")}
    if author_id:
        keepers.add(author_id)
    return keepers


async def is_keeper(
    redis_client: redis.Redis, store: StarStore, star_id: str, anon_ids: Collection[str]
) -> bool:
    """anon_ids 가운데 별지기가 있는지 (가입한 사람은 이어진 익명 ID가 여럿일 수 있음)"""
    if not anon_ids:
        return False
    author, replies = await star_author(redis_client, store, star_id)
    return not keepers_from(author, replies).isdisjoint(anon_ids)


def bigrams(text: str) -> set[str]:
    """글을 두 글자 묶음으로 나눕니다 (한국어 어미가 달라도 같은 낱말끼리 겹치게)."""
    out: set[str] = set()
    for word in re.findall(r"\w+", text.lower()):
        if len(word) == 1:
            continue
        for i in range(len(word) - 1):
            out.add(word[i : i + 2])
    return out


def similarity(a: set[str], b: set[str]) -> float:
    """두 글 묶음이 얼마나 겹치는지 (자카드, 0~1)"""
    if not a or not b:
        return 0.0
    return round(len(a & b) / len(a | b), 4)


async def suggest_links(
    redis_client: redis.Redis, store: StarStore, star_id: str, limit: int = 6
) -> list[dict]:
    """
    이 행성계와 이어 볼 만한 다른 행성계를 추천합니다.
    별과 이야기 글이 많이 겹치는 순서이고, 이미 이어졌거나 요청 중인 행성계는 뺍니다.
    """
    from app.services.lifecycle import star_to_post

    redis_service = RedisService(redis_client)
    me = await find_star(redis_service, store, star_id)
    if me is None:
        return []
    connected = {info.other for info in await links_of(redis_client, star_id)}

    active_ids = await redis_client.zrevrange("posts:active", 0, 299)
    candidates = [p for p in await redis_service.get_posts(active_ids) if p["status"] == "active"]
    permanent, _ = await store.list_stars(1, 200)
    candidates += [star_to_post(p) for p in permanent]
    candidates = [
        c
        for c in candidates
        if c["id"] != star_id and c["id"] not in connected and is_system(int(c.get("planets", 0)))
    ][:100]

    async def text_of(post: dict) -> set[str]:
        _, replies = await star_author(redis_client, store, post["id"])
        visible = [r.get("content", "") for r in replies if r.get("status") != "blinded"]
        return bigrams(" ".join([post.get("content", ""), *post.get("tags", []), *visible]))

    mine = await text_of(me)
    scored = []
    for c in candidates:
        scored.append((similarity(mine, await text_of(c)), int(c.get("planets", 0)), c))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["id"]))
    return [{"star": c, "similarity": sim} for sim, _, c in scored[:limit]]


async def remove_links_of(redis_client: redis.Redis, star_id: str) -> bool:
    """별 하나에 걸린 선을 모두 지웁니다. 지운 선이 있었으면 True."""
    pairs = await redis_client.smembers(_links_of_key(star_id))
    if not pairs:
        return False
    pipe = redis_client.pipeline(transaction=True)
    for pair in pairs:
        pipe.delete(_link_key(pair))
        pipe.srem(LINKS_ALL_KEY, pair)
        for end in pair.split("|"):
            if end != star_id:
                pipe.srem(_links_of_key(end), pair)
    pipe.delete(_links_of_key(star_id))
    await pipe.execute()
    return True


def is_system(planets: int) -> bool:
    return planets >= max(1, get_settings().system_min_planets)


async def find_star(
    redis_service: RedisService, store: StarStore, star_id: str
) -> Optional[dict]:
    """살아 있는 별이나 영원히 남는 별을 응답 모양으로 찾습니다. 없으면 None."""
    from app.services.lifecycle import star_to_post  # lifecycle이 이 모듈을 불러서 안에서 import

    post = await redis_service.get_post(star_id)
    if post:
        return post
    star = await store.get_star(star_id)
    return star_to_post(star) if star else None


async def cosmos(redis_client: redis.Redis, store: StarStore) -> dict:
    """
    우주 전체의 선과 은하를 계산합니다.

    서로 허락해 이어진 선 가운데 두 끝이 모두 남아 있고 가려지지 않은 행성계인 선만 돌려줍니다.
    두 끝 중 하나가 어디에도 없으면(사라졌거나 지워짐) 그 선은 지웁니다.
    """
    from app.services.lifecycle import star_to_post

    s = get_settings()
    result = {
        "links": [],
        "galaxies": [],
        "system_min_planets": s.system_min_planets,
        "galaxy_min_systems": s.galaxy_min_systems,
    }
    pairs = sorted(await redis_client.smembers(LINKS_ALL_KEY))
    if not pairs:
        return result

    pipe = redis_client.pipeline(transaction=False)
    for pair in pairs:
        pipe.hget(_link_key(pair), "state")
    states = await pipe.execute()

    ids = sorted({end for pair in pairs for end in pair.split("|")})
    found: dict[str, dict] = {p["id"]: p for p in await RedisService(redis_client).get_posts(ids)}
    for star_id in ids:
        if star_id not in found:
            star = await store.get_star(star_id)
            if star:
                found[star_id] = star_to_post(star)

    for star_id in ids:
        if star_id not in found:
            await remove_links_of(redis_client, star_id)

    def usable(star_id: str) -> bool:
        star = found.get(star_id)
        return bool(star) and star["status"] != "blinded" and is_system(int(star.get("planets", 0)))

    parent: dict[str, str] = {}

    def root(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for pair, data in zip(pairs, states):
        a, b = pair.split("|")
        if data != "linked" or not (usable(a) and usable(b)):
            continue
        result["links"].append({"a": a, "b": b})
        parent[root(a)] = root(b)

    groups: dict[str, list[str]] = {}
    for star_id in list(parent):
        groups.setdefault(root(star_id), []).append(star_id)
    galaxies = [
        sorted(members)
        for members in groups.values()
        if len(members) >= max(2, s.galaxy_min_systems)
    ]
    galaxies.sort(key=lambda m: m[0])
    result["galaxies"] = [{"id": f"galaxy_{m[0]}", "star_ids": m} for m in galaxies]
    return result
