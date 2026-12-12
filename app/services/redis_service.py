"""
Redis 비즈니스 로직 서비스

게시글의 TTL 관리, 카운터 증가, 마이그레이션 등 Redis 관련 모든 작업을 담당합니다.
Lua 스크립트를 사용하여 원자적 연산을 보장합니다.

모든 쓰기 스크립트는 게시글 키가 존재할 때만 동작합니다. 만료된 게시글에
HINCRBY/HSET을 하면 TTL 없는 '유령 키'가 생기기 때문입니다.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Optional, Literal

import redis.asyncio as redis

from app.core.config import get_settings
from app.schemas.post import PostStatus
from loguru import logger

settings = get_settings()

# Redis 키 구조
# post:{id} - HASH: 게시글 데이터 (TTL 포함)
# posts:active - ZSET: 활성 게시글 인덱스 (score=created_at)
# posts:expiring - ZSET: 만료 예정 게시글 (score=expire_at)
# posts:rank:views - ZSET: 뷰수 랭킹
# posts:rank:recs - ZSET: 추천수 랭킹
ACTIVE_KEY = "posts:active"
EXPIRING_KEY = "posts:expiring"
RANK_VIEWS_KEY = "posts:rank:views"
RANK_RECS_KEY = "posts:rank:recs"


def _post_key(post_id: str) -> str:
    return f"post:{post_id}"


def _now_ts() -> float:
    return datetime.now(timezone.utc).timestamp()


class RedisService:
    """
    Redis 비즈니스 로직 서비스

    모든 게시글 관련 Redis 연산을 캡슐화합니다.
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client

    async def create_post(self, content: str, tags: list[str]) -> dict:
        """
        새로운 게시글 생성

        Redis에 게시글을 저장하고 TTL을 설정합니다.

        Args:
            content: 게시글 내용
            tags: AI 태그 목록

        Returns:
            dict: 생성된 게시글 데이터
        """
        post_id = f"post_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        now_ts = now.timestamp()

        post_data = {
            "id": post_id,
            "content": content,
            "created_at": now.isoformat(),
            "created_at_ts": str(now_ts),
            "tags": json.dumps(tags, ensure_ascii=False),
            "views": "0",
            "recommendations": "0",
            "reports": "0",
            "status": PostStatus.ACTIVE.value,
        }

        # 게시글 저장 + 모든 인덱스를 하나의 트랜잭션으로 처리
        pipe = self.redis.pipeline(transaction=True)
        pipe.hset(_post_key(post_id), mapping=post_data)
        pipe.expire(_post_key(post_id), settings.post_default_ttl)
        pipe.zadd(ACTIVE_KEY, {post_id: now_ts})
        pipe.zadd(EXPIRING_KEY, {post_id: now_ts + settings.post_default_ttl})
        pipe.zadd(RANK_VIEWS_KEY, {post_id: 0})
        pipe.zadd(RANK_RECS_KEY, {post_id: 0})
        await pipe.execute()

        logger.info(f"게시글 생성됨: {post_id}")

        return {
            **post_data,
            "id": post_id,
            "tags": tags,
            "ttl_seconds": settings.post_default_ttl,
        }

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
        # 블라인드된 글은 본문과 태그를 응답에 싣지 않습니다.
        if status == PostStatus.BLINDED.value:
            content = ""
            tags = []
        else:
            content = post_data.get("content")

        return {
            "id": post_id,
            "content": content,
            "created_at": post_data.get("created_at"),
            "ttl_seconds": max(0, ttl),
            "tags": [str(t) for t in tags],
            "views": int(post_data.get("views", 0)),
            "recommendations": int(post_data.get("recommendations", 0)),
            "reports": int(post_data.get("reports", 0)),
            "status": status,
        }

    async def get_post(self, post_id: str) -> Optional[dict]:
        """
        게시글 조회 (읽기 전용, 조회수 증가 없음)

        목록, 랭킹, 존재 확인 등에서 사용합니다.
        상세 보기로 조회수를 올리려면 view_post()를 사용하세요.

        Args:
            post_id: 게시글 ID

        Returns:
            Optional[dict]: 게시글 데이터 (없으면 None)
        """
        key = _post_key(post_id)
        pipe = self.redis.pipeline(transaction=False)
        pipe.hgetall(key)
        pipe.ttl(key)
        post_data, ttl = await pipe.execute()

        if not post_data:
            return None

        return self._to_post(post_id, post_data, ttl)

    # Lua 스크립트: 조회수 원자적 증가 (게시글이 있을 때만)
    VIEW_SCRIPT = """
    if redis.call('EXISTS', KEYS[1]) == 0 then
        return -1
    end
    local views = redis.call('HINCRBY', KEYS[1], 'views', 1)
    redis.call('ZADD', KEYS[2], views, ARGV[1])
    return views
    """

    async def view_post(self, post_id: str) -> Optional[dict]:
        """
        게시글 상세 보기 (조회수 1 증가)

        Args:
            post_id: 게시글 ID

        Returns:
            Optional[dict]: 증가된 조회수가 반영된 게시글 데이터 (없으면 None)
        """
        views = await self.redis.eval(
            self.VIEW_SCRIPT, 2, _post_key(post_id), RANK_VIEWS_KEY, post_id
        )
        if int(views) < 0:
            return None

        return await self.get_post(post_id)

    async def get_active_posts(self, page: int = 1, per_page: int = 20) -> dict:
        """
        활성 게시글 목록 조회 (조회수 증가 없음)

        Args:
            page: 페이지 번호
            per_page: 페이지당 게시글 수

        Returns:
            dict: 게시글 목록 및 메타데이터
        """
        offset = (page - 1) * per_page

        # ZSET에서 최근 게시글 ID 목록 가져오기
        post_ids = await self.redis.zrevrange(ACTIVE_KEY, offset, offset + per_page - 1)

        posts = []
        for post_id in post_ids:
            post = await self.get_post(post_id)
            if post and post["status"] == PostStatus.ACTIVE.value:
                posts.append(post)

        total = await self.redis.zcard(ACTIVE_KEY)

        return {"posts": posts, "total": total, "page": page, "per_page": per_page}

    # Lua 스크립트: 추천 원자적 처리
    # 반환: {code, recommendations, ttl, extended}
    #   code 0 = 게시글 없음, -1 = 블라인드, 1 = 성공
    RECOMMEND_SCRIPT = """
    local key = KEYS[1]
    local threshold = tonumber(ARGV[1])
    local extension_ttl = tonumber(ARGV[2])
    local now = tonumber(ARGV[3])
    local post_id = ARGV[4]

    if redis.call('EXISTS', key) == 0 then
        return {0, 0, 0, 0}
    end

    local current_ttl = redis.call('TTL', key)

    -- 블라인드된 게시글은 추천 불가
    local status = redis.call('HGET', key, 'status')
    if status == 'blinded' then
        local recs = tonumber(redis.call('HGET', key, 'recommendations') or '0')
        return {-1, recs, current_ttl, 0}
    end

    local recs = redis.call('HINCRBY', key, 'recommendations', 1)
    redis.call('ZINCRBY', KEYS[2], 1, post_id)

    -- threshold번째 추천마다 TTL 연장
    local extended = 0
    if recs % threshold == 0 and current_ttl > 0 then
        current_ttl = current_ttl + extension_ttl
        redis.call('EXPIRE', key, current_ttl)
        -- 만료 인덱스도 같이 미뤄야 정리 작업이 연장된 글을 지우지 않음
        redis.call('ZADD', KEYS[3], now + current_ttl, post_id)
        extended = 1
    end

    return {1, recs, current_ttl, extended}
    """

    async def recommend_post(self, post_id: str) -> Optional[dict]:
        """
        게시글 추천

        Lua 스크립트로 원자적으로 추천수 증가 및 TTL 연장을 처리합니다.

        Args:
            post_id: 게시글 ID

        Returns:
            Optional[dict]: 추천 결과 (게시글이 없으면 None)
        """
        code, recs, ttl, extended = await self.redis.eval(
            self.RECOMMEND_SCRIPT,
            3,
            _post_key(post_id),
            RANK_RECS_KEY,
            EXPIRING_KEY,
            settings.recommendation_extension_threshold,
            settings.recommendation_extension_ttl,
            _now_ts(),
            post_id,
        )
        code, recs, ttl, extended = int(code), int(recs), int(ttl), bool(int(extended))

        if code == 0:
            return None

        if code == -1:
            return {
                "success": False,
                "recommendations": recs,
                "ttl_seconds": max(0, ttl),
                "message": "블라인드된 게시글은 추천할 수 없습니다.",
            }

        message = None
        if extended:
            message = (
                f"{recs}번째 추천! "
                f"{settings.recommendation_extension_ttl // 60}분 연장되었습니다."
            )

        return {
            "success": True,
            "recommendations": recs,
            "ttl_seconds": max(0, ttl),
            "message": message,
        }

    # Lua 스크립트: 신고 원자적 처리
    # 반환: {code, reports, newly_blinded}  (code 0 = 게시글 없음)
    REPORT_SCRIPT = """
    local key = KEYS[1]
    local blind_threshold = tonumber(ARGV[1])

    if redis.call('EXISTS', key) == 0 then
        return {0, 0, 0}
    end

    local reports = redis.call('HINCRBY', key, 'reports', 1)

    if reports >= blind_threshold then
        redis.call('HSET', key, 'status', 'blinded')
    end

    if reports == blind_threshold then
        return {1, reports, 1}
    end
    return {1, reports, 0}
    """

    async def report_post(self, post_id: str) -> Optional[dict]:
        """
        게시글 신고

        Lua 스크립트로 원자적으로 신고수 증가 및 블라인드 처리를 수행합니다.

        Args:
            post_id: 게시글 ID

        Returns:
            Optional[dict]: 신고 결과 (게시글이 없으면 None)
        """
        code, reports, newly_blinded = await self.redis.eval(
            self.REPORT_SCRIPT,
            1,
            _post_key(post_id),
            settings.report_blind_threshold,
        )
        code, reports, newly_blinded = int(code), int(reports), bool(int(newly_blinded))

        if code == 0:
            return None

        if newly_blinded:
            message = f"{settings.report_blind_threshold}번째 신고로 게시글이 블라인드되었습니다."
            logger.warning(f"게시글 블라인드됨: {post_id}, 신고수: {reports}")
        else:
            message = "게시글이 신고되었습니다."

        return {"success": True, "reports": reports, "message": message}

    # Lua 스크립트: 태그 저장 (게시글이 있을 때만)
    SET_TAGS_SCRIPT = """
    if redis.call('EXISTS', KEYS[1]) == 0 then
        return 0
    end
    redis.call('HSET', KEYS[1], 'tags', ARGV[1])
    return 1
    """

    async def update_tags(self, post_id: str, tags: list[str]) -> bool:
        """
        AI 태그 저장

        게시글이 이미 만료됐으면 저장하지 않습니다 (유령 키 방지).

        Returns:
            bool: 저장 여부
        """
        saved = await self.redis.eval(
            self.SET_TAGS_SCRIPT,
            1,
            _post_key(post_id),
            json.dumps(tags, ensure_ascii=False),
        )
        return bool(int(saved))

    async def cleanup_expired_indexes(self):
        """
        만료된 게시글 인덱스 정리

        posts:expiring에서 만료 시각이 지난 게시글을 찾아,
        - 게시글이 이미 사라졌으면 모든 인덱스에서 제거하고
        - 아직 살아 있으면(연장 등) 실제 TTL로 만료 시각을 다시 맞춥니다.
        주기적으로 실행되어야 합니다.
        """
        now = _now_ts()

        candidate_ids = await self.redis.zrangebyscore(EXPIRING_KEY, 0, now)

        if not candidate_ids:
            return

        pipe = self.redis.pipeline(transaction=False)
        for post_id in candidate_ids:
            pipe.ttl(_post_key(post_id))
        ttls = await pipe.execute()

        removed = 0
        pipe = self.redis.pipeline(transaction=True)
        for post_id, ttl in zip(candidate_ids, ttls):
            if ttl > 0:
                # 아직 살아 있는 글: 만료 인덱스만 실제 값으로 보정
                pipe.zadd(EXPIRING_KEY, {post_id: now + ttl})
            elif ttl == -2:
                # 키가 없음: 진짜 만료
                pipe.zrem(ACTIVE_KEY, post_id)
                pipe.zrem(EXPIRING_KEY, post_id)
                pipe.zrem(RANK_VIEWS_KEY, post_id)
                pipe.zrem(RANK_RECS_KEY, post_id)
                removed += 1
            else:
                # TTL 없는 키 (-1): 정상 흐름에서는 생기지 않음
                logger.warning(f"TTL 없는 게시글 키 발견: {post_id}")
        await pipe.execute()

        if removed:
            logger.info(f"만료된 인덱스 정리됨: {removed}개")

    async def get_ranking(
        self, rank_type: Literal["views", "recs"], limit: int = 10
    ) -> list[dict]:
        """
        랭킹 조회 (조회수 증가 없음, 블라인드·만료 글 제외)

        Args:
            rank_type: 랭킹 타입 ("views" 또는 "recs")
            limit: 가져올 개수

        Returns:
            list[dict]: 랭킹 리스트
        """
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
            for post_id, score in entries:
                post = await self.get_post(post_id)
                if post and post["status"] != PostStatus.BLINDED.value:
                    ranking.append({"post": post, "score": int(score)})
                    if len(ranking) >= limit:
                        break
            start += batch

        return ranking
