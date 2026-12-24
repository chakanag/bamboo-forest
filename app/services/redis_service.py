"""
Redis 비즈니스 로직 서비스

살아 있는 별(수명이 있는 별)의 TTL, 밝기 점수, 1인 1회 반응, 영구 승격 대기열을
담당합니다. Lua 스크립트로 원자적 연산을 보장합니다.

모든 쓰기 스크립트는 별 키가 존재할 때만 동작합니다. 만료된 별에
HINCRBY/HSET을 하면 TTL 없는 '유령 키'가 생기기 때문입니다.

수명 규칙:
- 별은 post_default_ttl초 동안 삽니다.
- 1인 1회 조회는 star_view_points점, 1인 1회 공감은 star_recommend_points점입니다.
- 점수 1점마다 남은 수명이 star_seconds_per_point초 늘어납니다(상한 star_max_ttl).
- 점수가 star_permanent_score에 닿으면 상태가 permanent가 되고 TTL이 풀리며
  승격 대기열(posts:promote)에 들어갑니다. lifecycle.migrate_promoted가
  영구 저장소로 옮긴 뒤 Redis에서 지웁니다.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import redis.asyncio as redis

from app.core.config import get_settings
from app.schemas.post import PostStatus
from loguru import logger

settings = get_settings()

# Redis 키 구조
# post:{id}        - HASH: 별 데이터 (TTL 포함)
# post:{id}:acts   - HASH: 1인 1회 반응 기록 (v:/r:/x: + 익명 ID), 별과 같은 TTL
#                    이야기 관련: p:(이야기 점수) q:(이야기 공감 점수) + 익명 ID,
#                    rr:/rx: + 이야기 ID + : + 익명 ID (이야기 공감·신고)
# post:{id}:replies - HASH: 이 별에 이어 쓴 이야기(행성), 별과 같은 TTL
#                    {이야기 ID}: 내용 JSON, {이야기 ID}:r 공감수, {이야기 ID}:x 신고수,
#                    {이야기 ID}:s 상태 (app/services/star_systems.py)
# posts:active     - ZSET: 활성 별 인덱스 (score=created_at)
# posts:expiring   - ZSET: 만료 예정 별 (score=expire_at)
# posts:promote    - ZSET: 영구 저장소로 옮길 별 (score=승격 시각)
# posts:rank:views - ZSET: 조회수 랭킹
# posts:rank:recs  - ZSET: 공감수 랭킹
ACTIVE_KEY = "posts:active"
EXPIRING_KEY = "posts:expiring"
PROMOTE_KEY = "posts:promote"
RANK_VIEWS_KEY = "posts:rank:views"
RANK_RECS_KEY = "posts:rank:recs"

ACT_PREFIX = {"view": "v:", "recommend": "r:", "report": "x:"}
ACT_KIND = {prefix: kind for kind, prefix in ACT_PREFIX.items()}

# 스크립트 결과 코드
NOT_FOUND = 0  # 별 없음 (만료됐거나 이미 영구 저장소로 옮겨짐)
OK = 1  # 반영됨
DUPLICATE = 2  # 같은 익명 ID가 이미 한 반응
PENDING_PERMANENT = 3  # 영구 승격 후 저장소로 옮기는 중
BLINDED = -1  # 블라인드된 별


def _post_key(post_id: str) -> str:
    return f"post:{post_id}"


def _acts_key(post_id: str) -> str:
    return f"post:{post_id}:acts"


def _replies_key(post_id: str) -> str:
    return f"post:{post_id}:replies"


def _now_ts() -> float:
    return datetime.now(timezone.utc).timestamp()


def brightness(score: int, status: str) -> float:
    """밝기 0~1: 영구 별은 1, 나머지는 영구 기준 점수 대비 비율"""
    if status == PostStatus.PERMANENT.value:
        return 1.0
    threshold = max(1, settings.star_permanent_score)
    return round(min(1.0, max(0, score) / threshold), 3)


@dataclass
class Engagement:
    """조회·공감 스크립트 결과"""

    code: int
    count: int  # 조회수 또는 공감수
    ttl: int
    score: int
    promoted: bool = False


@dataclass
class ReportOutcome:
    code: int
    reports: int
    newly_blinded: bool = False


class RedisService:
    """
    Redis 비즈니스 로직 서비스

    모든 별 관련 Redis 연산을 캡슐화합니다.
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client

    async def create_post(
        self,
        content: str,
        tags: list[str],
        author_id: Optional[str] = None,
        content_type: str = "text",
    ) -> dict:
        """
        새로운 별 생성

        Args:
            content: 별 내용
            tags: AI 태그 목록
            author_id: 작성한 익명 ID (응답에는 싣지 않음)
            content_type: 콘텐츠 종류 (지금은 text만)

        Returns:
            dict: 생성된 별 데이터 (응답용)
        """
        post_id = f"post_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        now_ts = now.timestamp()

        post_data = {
            "id": post_id,
            "content_type": content_type,
            "content": content,
            "created_at": now.isoformat(),
            "created_at_ts": str(now_ts),
            "tags": json.dumps(tags, ensure_ascii=False),
            "author_id": author_id or "",
            "views": "0",
            "recommendations": "0",
            "reports": "0",
            "score": "0",
            "status": PostStatus.ACTIVE.value,
        }

        # 별 저장 + 모든 인덱스를 하나의 트랜잭션으로 처리
        pipe = self.redis.pipeline(transaction=True)
        pipe.hset(_post_key(post_id), mapping=post_data)
        pipe.expire(_post_key(post_id), settings.post_default_ttl)
        pipe.zadd(ACTIVE_KEY, {post_id: now_ts})
        pipe.zadd(EXPIRING_KEY, {post_id: now_ts + settings.post_default_ttl})
        pipe.zadd(RANK_VIEWS_KEY, {post_id: 0})
        pipe.zadd(RANK_RECS_KEY, {post_id: 0})
        await pipe.execute()

        logger.info(f"별 생성됨: {post_id}")

        return self._to_post(post_id, post_data, settings.post_default_ttl)

    @staticmethod
    def _to_post(post_id: str, post_data: dict, ttl: int) -> dict:
        """Redis HASH 데이터를 응답용 dict로 변환"""
        try:
            tags = json.loads(post_data.get("tags") or "[]")
        except (TypeError, ValueError):
            tags = []
        if not isinstance(tags, list):
            tags = []

        status = post_data.get("status", PostStatus.ACTIVE.value)
        # 블라인드된 별은 본문과 태그를 응답에 싣지 않습니다.
        if status == PostStatus.BLINDED.value:
            content = ""
            tags = []
        else:
            content = post_data.get("content")

        score = int(post_data.get("score", 0))
        if status == PostStatus.PERMANENT.value or ttl < 0:
            ttl_seconds = 0
            expires_at = None
        else:
            ttl_seconds = max(0, ttl)
            expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
            ).isoformat()

        return {
            "id": post_id,
            "content_type": post_data.get("content_type") or "text",
            "content": content,
            "created_at": post_data.get("created_at"),
            "ttl_seconds": ttl_seconds,
            "expires_at": expires_at,
            "tags": [str(t) for t in tags],
            "views": int(post_data.get("views", 0)),
            "recommendations": int(post_data.get("recommendations", 0)),
            "reports": int(post_data.get("reports", 0)),
            "score": score,
            "brightness": brightness(score, status),
            "status": status,
            "planets": int(post_data.get("planets", 0)),
        }

    async def get_post(self, post_id: str) -> Optional[dict]:
        """별 조회 (읽기 전용, 조회수 증가 없음)"""
        posts = await self.get_posts([post_id])
        return posts[0] if posts else None

    async def get_posts(self, post_ids: list[str]) -> list[dict]:
        """
        여러 별을 한 번의 왕복으로 조회합니다 (목록·랭킹의 N+1 방지).
        만료된 별은 빠지고, 순서는 post_ids를 따릅니다.
        """
        if not post_ids:
            return []
        pipe = self.redis.pipeline(transaction=False)
        for post_id in post_ids:
            pipe.hgetall(_post_key(post_id))
            pipe.ttl(_post_key(post_id))
        results = await pipe.execute()

        posts = []
        for i, post_id in enumerate(post_ids):
            data, ttl = results[2 * i], results[2 * i + 1]
            if data:
                posts.append(self._to_post(post_id, data, ttl))
        return posts

    # Lua 스크립트: 1인 1회 조회·공감 + 점수·수명 + 영구 승격
    # KEYS: 1 별, 2 반응 기록, 3 랭킹, 4 만료 인덱스, 5 승격 대기열, 6 이야기
    # ARGV: 1 반응 필드(v:/r: + 익명 ID), 2 카운터 필드, 3 점수, 4 점당 초,
    #       5 최대 남은 수명, 6 영구 기준 점수, 7 현재 시각, 8 별 ID
    # 반환: {code, count, ttl, score, promoted}
    ENGAGE_SCRIPT = """
    local key = KEYS[1]
    if redis.call('EXISTS', key) == 0 then
        return {0, 0, 0, 0, 0}
    end

    local status = redis.call('HGET', key, 'status')
    local ttl = redis.call('TTL', key)
    local count = tonumber(redis.call('HGET', key, ARGV[2]) or '0')
    local score = tonumber(redis.call('HGET', key, 'score') or '0')

    if status == 'permanent' then
        return {3, count, ttl, score, 0}
    end
    if status == 'blinded' then
        return {-1, count, ttl, score, 0}
    end
    if redis.call('HSETNX', KEYS[2], ARGV[1], ARGV[7]) == 0 then
        return {2, count, ttl, score, 0}
    end

    count = redis.call('HINCRBY', key, ARGV[2], 1)
    redis.call('ZINCRBY', KEYS[3], 1, ARGV[8])
    score = redis.call('HINCRBY', key, 'score', tonumber(ARGV[3]))
    local now = tonumber(ARGV[7])

    if score >= tonumber(ARGV[6]) then
        -- 영원히 남는 별: TTL을 풀고 저장소로 옮길 대기열에 넣습니다.
        redis.call('HSET', key, 'status', 'permanent')
        redis.call('PERSIST', key)
        redis.call('PERSIST', KEYS[2])
        redis.call('PERSIST', KEYS[6])
        redis.call('ZREM', KEYS[4], ARGV[8])
        redis.call('ZADD', KEYS[5], now, ARGV[8])
        return {1, count, -1, score, 1}
    end

    local new_ttl = math.min(ttl + tonumber(ARGV[3]) * tonumber(ARGV[4]), tonumber(ARGV[5]))
    if new_ttl > ttl then
        redis.call('EXPIRE', key, new_ttl)
        ttl = new_ttl
        -- 만료 인덱스도 같이 미뤄야 정리 작업이 연장된 별을 지우지 않음
        redis.call('ZADD', KEYS[4], now + ttl, ARGV[8])
    end
    -- 반응 기록과 이야기는 별과 함께 사라집니다.
    redis.call('EXPIRE', KEYS[2], ttl)
    redis.call('EXPIRE', KEYS[6], ttl)
    return {1, count, ttl, score, 0}
    """

    async def _engage(
        self, post_id: str, anon_id: str, kind: Literal["view", "recommend"]
    ) -> Engagement:
        if kind == "view":
            counter, rank_key, points = "views", RANK_VIEWS_KEY, settings.star_view_points
        else:
            counter, rank_key, points = (
                "recommendations",
                RANK_RECS_KEY,
                settings.star_recommend_points,
            )
        code, count, ttl, score, promoted = await self.redis.eval(
            self.ENGAGE_SCRIPT,
            6,
            _post_key(post_id),
            _acts_key(post_id),
            rank_key,
            EXPIRING_KEY,
            PROMOTE_KEY,
            _replies_key(post_id),
            ACT_PREFIX[kind] + anon_id,
            counter,
            points,
            settings.star_seconds_per_point,
            settings.star_max_ttl,
            settings.star_permanent_score,
            _now_ts(),
            post_id,
        )
        result = Engagement(int(code), int(count), int(ttl), int(score), bool(int(promoted)))
        if result.promoted:
            logger.info(f"영원히 남는 별로 승격: {post_id}, 점수: {result.score}")
        return result

    async def view_post(self, post_id: str, anon_id: str) -> Engagement:
        """상세 보기: 익명 ID당 한 번만 조회수와 점수를 올립니다."""
        return await self._engage(post_id, anon_id, "view")

    async def recommend_post(self, post_id: str, anon_id: str) -> Engagement:
        """공감: 익명 ID당 한 번만 공감수와 점수를 올립니다."""
        return await self._engage(post_id, anon_id, "recommend")

    async def get_active_posts(self, page: int = 1, per_page: int = 20) -> dict:
        """활성 별 목록 조회 (조회수 증가 없음)"""
        offset = (page - 1) * per_page
        post_ids = await self.redis.zrevrange(ACTIVE_KEY, offset, offset + per_page - 1)

        posts = [
            post
            for post in await self.get_posts(post_ids)
            if post["status"] == PostStatus.ACTIVE.value
        ]
        total = await self.redis.zcard(ACTIVE_KEY)

        return {"posts": posts, "total": total, "page": page, "per_page": per_page}

    # Lua 스크립트: 1인 1회 신고
    # KEYS: 1 별, 2 반응 기록 / ARGV: 1 반응 필드, 2 블라인드 기준, 3 현재 시각
    # 반환: {code, reports, newly_blinded}
    REPORT_SCRIPT = """
    local key = KEYS[1]
    if redis.call('EXISTS', key) == 0 then
        return {0, 0, 0}
    end

    local status = redis.call('HGET', key, 'status')
    local reports = tonumber(redis.call('HGET', key, 'reports') or '0')
    if status == 'permanent' then
        return {3, reports, 0}
    end
    if redis.call('HSETNX', KEYS[2], ARGV[1], ARGV[3]) == 0 then
        return {2, reports, 0}
    end
    local ttl = redis.call('TTL', key)
    if ttl > 0 then
        redis.call('EXPIRE', KEYS[2], ttl)
    end

    local threshold = tonumber(ARGV[2])
    reports = redis.call('HINCRBY', key, 'reports', 1)
    if reports >= threshold then
        redis.call('HSET', key, 'status', 'blinded')
    end
    if reports == threshold then
        return {1, reports, 1}
    end
    return {1, reports, 0}
    """

    async def report_post(self, post_id: str, anon_id: str) -> ReportOutcome:
        """신고: 익명 ID당 한 번만 셉니다. 기준에 닿으면 블라인드합니다."""
        code, reports, newly_blinded = await self.redis.eval(
            self.REPORT_SCRIPT,
            2,
            _post_key(post_id),
            _acts_key(post_id),
            ACT_PREFIX["report"] + anon_id,
            settings.report_blind_threshold,
            _now_ts(),
        )
        outcome = ReportOutcome(int(code), int(reports), bool(int(newly_blinded)))
        if outcome.newly_blinded:
            logger.warning(f"별 블라인드됨: {post_id}, 신고수: {outcome.reports}")
        return outcome

    # Lua 스크립트: 태그 저장 (별이 있을 때만)
    SET_TAGS_SCRIPT = """
    if redis.call('EXISTS', KEYS[1]) == 0 then
        return 0
    end
    redis.call('HSET', KEYS[1], 'tags', ARGV[1])
    return 1
    """

    async def update_tags(self, post_id: str, tags: list[str]) -> bool:
        """AI 태그 저장. 별이 이미 만료됐으면 저장하지 않습니다 (유령 키 방지)."""
        saved = await self.redis.eval(
            self.SET_TAGS_SCRIPT,
            1,
            _post_key(post_id),
            json.dumps(tags, ensure_ascii=False),
        )
        return bool(int(saved))

    async def pending_promotions(self, limit: int = 100) -> list[str]:
        """영구 저장소로 옮길 별 ID 목록"""
        return await self.redis.zrange(PROMOTE_KEY, 0, limit - 1)

    async def load_for_promotion(
        self, post_id: str
    ) -> tuple[Optional[dict], list[tuple[str, str]]]:
        """승격된 별의 원본 데이터와 반응 기록(익명 ID, 종류)을 읽습니다."""
        pipe = self.redis.pipeline(transaction=True)
        pipe.hgetall(_post_key(post_id))
        pipe.hgetall(_acts_key(post_id))
        pipe.zscore(PROMOTE_KEY, post_id)
        data, acts, promoted_ts = await pipe.execute()
        if not data or data.get("status") != PostStatus.PERMANENT.value:
            return None, []

        try:
            tags = json.loads(data.get("tags") or "[]")
        except (TypeError, ValueError):
            tags = []

        star = {
            "id": post_id,
            "content_type": data.get("content_type") or "text",
            "content": data.get("content", ""),
            "tags": tags if isinstance(tags, list) else [],
            "author_id": data.get("author_id") or None,
            "created_at": data.get("created_at"),
            "promoted_at": datetime.fromtimestamp(
                promoted_ts or _now_ts(), timezone.utc
            ).isoformat(),
            "views": int(data.get("views", 0)),
            "recommendations": int(data.get("recommendations", 0)),
            "reports": int(data.get("reports", 0)),
            "score": int(data.get("score", 0)),
            "status": PostStatus.PERMANENT.value,
        }
        reactions = []
        for field in acts:
            prefix, _, anon_id = field.partition(":")
            kind = ACT_KIND.get(prefix + ":")
            if kind and anon_id:
                reactions.append((anon_id, kind))
        return star, reactions

    async def drop_promoted(self, post_id: str) -> None:
        """영구 저장소에 옮긴 별을 Redis에서 지웁니다."""
        pipe = self.redis.pipeline(transaction=True)
        pipe.delete(_post_key(post_id), _acts_key(post_id), _replies_key(post_id))
        for key in (ACTIVE_KEY, EXPIRING_KEY, PROMOTE_KEY, RANK_VIEWS_KEY, RANK_RECS_KEY):
            pipe.zrem(key, post_id)
        await pipe.execute()

    async def remove_post(self, post_id: str) -> bool:
        """관리자 삭제: 살아 있는 별과 반응 기록, 모든 인덱스를 지웁니다. 있었으면 True."""
        pipe = self.redis.pipeline(transaction=True)
        pipe.delete(_post_key(post_id), _acts_key(post_id), _replies_key(post_id))
        for key in (ACTIVE_KEY, EXPIRING_KEY, PROMOTE_KEY, RANK_VIEWS_KEY, RANK_RECS_KEY):
            pipe.zrem(key, post_id)
        results = await pipe.execute()
        return bool(results[0])

    async def get_post_raw(self, post_id: str) -> Optional[dict]:
        """관리자용: 블라인드된 별도 본문을 그대로 돌려줍니다. 없으면 None."""
        pipe = self.redis.pipeline(transaction=True)
        pipe.hgetall(_post_key(post_id))
        pipe.ttl(_post_key(post_id))
        data, ttl = await pipe.execute()
        if not data:
            return None
        post = self._to_post(post_id, data, int(ttl))
        post["content"] = data.get("content", "")
        return post

    async def list_live_for_admin(
        self,
        page: int,
        per_page: int,
        query: Optional[str],
        reported_only: bool,
        scan_limit: int = 1000,
    ) -> tuple[list[dict], int]:
        """
        관리자용 살아 있는 별 목록: 블라인드된 별도 본문과 함께, 최신순.
        최근 scan_limit개 안에서 본문 검색·신고 거르기를 합니다.
        """
        post_ids = await self.redis.zrevrange(ACTIVE_KEY, 0, scan_limit - 1)
        if not post_ids:
            return [], 0
        pipe = self.redis.pipeline(transaction=False)
        for post_id in post_ids:
            pipe.hgetall(_post_key(post_id))
            pipe.ttl(_post_key(post_id))
        results = await pipe.execute()
        needle = (query or "").casefold()
        matched = []
        for i, post_id in enumerate(post_ids):
            data, ttl = results[2 * i], results[2 * i + 1]
            if not data:
                continue
            content = data.get("content", "")
            if needle and needle not in content.casefold():
                continue
            if reported_only and int(data.get("reports", 0)) <= 0:
                continue
            post = self._to_post(post_id, data, int(ttl))
            post["content"] = content
            matched.append(post)
        start = (page - 1) * per_page
        return matched[start : start + per_page], len(matched)

    async def cleanup_expired_indexes(self) -> list[str]:
        """
        만료된 별 인덱스 정리

        posts:expiring에서 만료 시각이 지난 별을 찾아,
        - 별이 이미 사라졌으면 모든 인덱스에서 제거하고
        - 아직 살아 있으면(연장 등) 실제 TTL로 만료 시각을 다시 맞춥니다.
        주기적으로 실행되어야 합니다.

        Returns:
            list[str]: 이번에 사라진 것으로 정리한 별 ID (소멸 이벤트용)
        """
        now = _now_ts()

        candidate_ids = await self.redis.zrangebyscore(EXPIRING_KEY, 0, now)

        if not candidate_ids:
            return []

        pipe = self.redis.pipeline(transaction=False)
        for post_id in candidate_ids:
            pipe.ttl(_post_key(post_id))
        ttls = await pipe.execute()

        removed: list[str] = []
        pipe = self.redis.pipeline(transaction=True)
        for post_id, ttl in zip(candidate_ids, ttls):
            if ttl > 0:
                # 아직 살아 있는 별: 만료 인덱스만 실제 값으로 보정
                pipe.zadd(EXPIRING_KEY, {post_id: now + ttl})
            elif ttl == -2:
                # 키가 없음: 진짜 만료
                pipe.zrem(ACTIVE_KEY, post_id)
                pipe.zrem(EXPIRING_KEY, post_id)
                pipe.zrem(RANK_VIEWS_KEY, post_id)
                pipe.zrem(RANK_RECS_KEY, post_id)
                removed.append(post_id)
            else:
                # TTL 없는 키 (-1): 영구 승격된 별은 승격 대기열이 처리합니다.
                pipe.zrem(EXPIRING_KEY, post_id)
                logger.warning(f"TTL 없는 별 키 발견: {post_id}")
        await pipe.execute()

        if removed:
            logger.info(f"만료된 인덱스 정리됨: {len(removed)}개")
        return removed

    async def get_ranking(
        self, rank_type: Literal["views", "recs"], limit: int = 10
    ) -> list[dict]:
        """랭킹 조회 (조회수 증가 없음, 활성 별만)"""
        rank_key = f"posts:rank:{rank_type}"
        ranking: list[dict] = []
        start = 0
        batch = max(limit, 10)

        while len(ranking) < limit:
            entries = await self.redis.zrevrange(
                rank_key, start, start + batch - 1, withscores=True
            )
            if not entries:
                break
            scores = dict(entries)
            for post in await self.get_posts([post_id for post_id, _ in entries]):
                if post["status"] == PostStatus.ACTIVE.value:
                    ranking.append({"post": post, "score": int(scores[post["id"]])})
                    if len(ranking) >= limit:
                        break
            start += batch

        return ranking
