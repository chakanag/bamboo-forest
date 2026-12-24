"""
익명 사용 통계 (베타 지표)

개인을 알아볼 수 없는 하루 단위 숫자만 Redis에 남깁니다.

- metrics:day:{YYYY-MM-DD}          해시. 이벤트 이름 → 그날 횟수
- metrics:day:{YYYY-MM-DD}:active   HyperLogLog. 그날 활동한 익명 ID 수 (대략값, 오차 약 1%)
- metrics:errors                     최근 서버 오류 50개 (시각, 요청 방법, 경로, 오류 종류)

HyperLogLog는 익명 ID 자체를 저장하지 않고 개수를 세는 데 필요한 값만 남기므로,
통계에서 어떤 익명 ID가 활동했는지는 다시 꺼낼 수 없습니다. 날짜는 한국 시간 기준입니다.
통계 기록이 실패해도 원래 요청은 그대로 처리합니다.
"""

import json
from datetime import datetime, timedelta, timezone
from typing import Optional

import redis.asyncio as redis
from loguru import logger

from app.core.config import get_settings

KST = timezone(timedelta(hours=9))

# 관리자 화면에 보여 줄 이벤트 (순서대로)
EVENTS = (
    "new_devices",  # 새 익명 ID 발급
    "invites_used",  # 초대 코드로 들어옴
    "stars",  # 별 작성
    "views",  # 1인 1회 조회
    "recommends",  # 공감
    "reports",  # 신고
    "replies",  # 이야기(행성) 쓰기
    "links",  # 행성계 잇기
    "permanent",  # 영원히 남는 별이 됨
    "faded",  # 사라진 별
    "feedback",  # 의견
    "errors",  # 서버 오류 (5xx)
)

ERRORS_KEY = "metrics:errors"
ERRORS_KEEP = 50
ERRORS_TTL = 30 * 86400


def today(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(KST).date().isoformat()


def _day_key(day: str) -> str:
    return f"metrics:day:{day}"


def _active_key(day: str) -> str:
    return f"metrics:day:{day}:active"


def _ttl() -> int:
    return max(1, get_settings().metrics_retention_days) * 86400


async def record(
    redis_client: redis.Redis,
    event: str,
    anon_id: Optional[str] = None,
    amount: int = 1,
) -> None:
    """이벤트 한 번(또는 amount번)을 셉니다. anon_id를 주면 그날 활동한 사람으로도 셉니다."""
    try:
        day = today()
        ttl = _ttl()
        pipe = redis_client.pipeline(transaction=False)
        if amount:
            pipe.hincrby(_day_key(day), event, amount)
            pipe.expire(_day_key(day), ttl)
        if anon_id:
            pipe.pfadd(_active_key(day), anon_id)
            pipe.expire(_active_key(day), ttl)
        await pipe.execute()
    except Exception as e:
        logger.warning(f"통계 기록 실패 ({event}): {type(e).__name__}")


async def touch(redis_client: redis.Redis, anon_id: str) -> None:
    """이벤트 수는 올리지 않고 그날 활동한 사람으로만 셉니다."""
    await record(redis_client, "active", anon_id, amount=0)


async def record_error(
    redis_client: redis.Redis, method: str, path: str, kind: str
) -> None:
    """서버 오류를 세고 최근 오류 목록에 남깁니다 (요청 본문·IP·토큰은 남기지 않음)."""
    await record(redis_client, "errors")
    try:
        entry = json.dumps(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "method": method,
                "path": path[:200],
                "kind": kind[:100],
            },
            ensure_ascii=False,
        )
        pipe = redis_client.pipeline(transaction=False)
        pipe.lpush(ERRORS_KEY, entry)
        pipe.ltrim(ERRORS_KEY, 0, ERRORS_KEEP - 1)
        pipe.expire(ERRORS_KEY, ERRORS_TTL)
        await pipe.execute()
    except Exception as e:
        logger.warning(f"오류 기록 실패: {type(e).__name__}")


def _days(count: int, now: Optional[datetime] = None) -> list[str]:
    end = (now or datetime.now(timezone.utc)).astimezone(KST).date()
    return [(end - timedelta(days=i)).isoformat() for i in range(count)]


async def summary(
    redis_client: redis.Redis, days: int = 14, now: Optional[datetime] = None
) -> dict:
    """최근 days일의 하루별 숫자와 7일·전체 합계, 최근 오류를 돌려줍니다 (최신 날짜 먼저)."""
    day_list = _days(days, now)
    pipe = redis_client.pipeline(transaction=False)
    for day in day_list:
        pipe.hgetall(_day_key(day))
        pipe.pfcount(_active_key(day))
    raw = await pipe.execute()

    rows = []
    for i, day in enumerate(day_list):
        counts = raw[i * 2] or {}
        row = {"date": day, "active": int(raw[i * 2 + 1] or 0)}
        for event in EVENTS:
            row[event] = int(counts.get(event, 0))
        rows.append(row)

    week = day_list[:7]
    week_active = await redis_client.pfcount(*[_active_key(d) for d in week]) if week else 0
    totals = {event: sum(r[event] for r in rows) for event in EVENTS}

    errors = []
    for item in await redis_client.lrange(ERRORS_KEY, 0, ERRORS_KEEP - 1):
        try:
            errors.append(json.loads(item))
        except (TypeError, ValueError):
            continue

    return {
        "days": rows,
        "weekly_active": int(week_active or 0),
        "totals": totals,
        "recent_errors": errors,
    }

