"""
실시간 별 이벤트 (SSE)

별이 태어나고, 밝아지고, 영원히 남거나, 가려지거나, 사라질 때 이벤트를 냅니다.

흐름:
- API가 변화를 만들 때 Redis Pub/Sub 채널(stars:events)에 이벤트를 발행합니다.
  API 서버가 여러 대여도 모든 구독자가 같은 이벤트를 받습니다.
- 프로세스마다 EventHub 하나가 채널을 한 번만 구독하고, 접속한 브라우저마다 둔
  메모리 큐로 나눠 줍니다. 구독자마다 Redis 연결을 따로 잡지 않으므로 연결 풀이
  바닥나지 않습니다.
- GET /api/v1/stream 이 큐를 text/event-stream으로 흘려보냅니다.

이벤트 종류 (event: 이름, data: JSON):
- star.born       새 별. data는 별 전체 (PostResponse)
- star.updated    바뀐 값만. data는 {"id", ...바뀐 필드}. 남은 수명(ttl_seconds)이
                  있으면 받은 시각 기준으로 다시 계산합니다.
- star.permanent  영원히 남는 별이 됨. data는 별 전체
- star.blinded    신고로 가려짐. data는 {"id"}
- star.faded      수명이 다해 사라짐. data는 {"id"}
- reply.born      별에 이야기(행성)가 이어짐. data는 이야기 전체 (ReplyResponse, star_id 포함)
- reply.blinded   이야기가 신고로 가려짐. data는 {"id", "star_id"}
- cosmos.updated  행성계 사이의 선이나 은하가 바뀜. data는 {}. GET /api/v1/cosmos를 다시 읽습니다.
- resync          놓친 이벤트가 있을 수 있음. 클라이언트는 목록을 다시 불러옵니다.
- ready           연결 직후 한 번. 이 시점 뒤의 변화부터 받습니다.

발행 실패는 요청을 실패시키지 않습니다. 클라이언트는 주기적으로 목록을 다시 불러와
놓친 변화를 맞춥니다.
"""

import asyncio
import json
from typing import Any, Awaitable, Callable, Optional

import redis.asyncio as redis
from loguru import logger

CHANNEL = "stars:events"

STAR_BORN = "star.born"
STAR_UPDATED = "star.updated"
STAR_PERMANENT = "star.permanent"
STAR_BLINDED = "star.blinded"
STAR_FADED = "star.faded"
REPLY_BORN = "reply.born"
REPLY_BLINDED = "reply.blinded"
COSMOS_UPDATED = "cosmos.updated"
RESYNC = "resync"

EVENT_TYPES = (
    STAR_BORN,
    STAR_UPDATED,
    STAR_PERMANENT,
    STAR_BLINDED,
    STAR_FADED,
    REPLY_BORN,
    REPLY_BLINDED,
    COSMOS_UPDATED,
    RESYNC,
)

Event = dict[str, Any]


def make_event(event_type: str, data: dict[str, Any]) -> Event:
    return {"type": event_type, "data": data}


async def publish(redis_client: redis.Redis, event_type: str, data: dict[str, Any]) -> None:
    """이벤트 발행. 실패해도 예외를 올리지 않습니다."""
    try:
        payload = json.dumps(make_event(event_type, data), ensure_ascii=False, default=str)
        await redis_client.publish(CHANNEL, payload)
    except Exception as e:
        logger.warning(f"별 이벤트 발행 실패 ({event_type}): {type(e).__name__}")


def format_sse(event: Event) -> str:
    """이벤트 하나를 SSE 문자열로 바꿉니다."""
    data = json.dumps(event.get("data", {}), ensure_ascii=False, default=str)
    return f"event: {event['type']}\ndata: {data}\n\n"


class HubFull(Exception):
    """동시 구독 수 상한에 닿음"""


class Subscription:
    """구독자 한 명의 이벤트 큐"""

    def __init__(self, queue_size: int, owner: Optional[str] = None):
        self.owner = owner
        self.queue: asyncio.Queue[Optional[Event]] = asyncio.Queue(maxsize=max(1, queue_size))

    def offer(self, event: Optional[Event]) -> None:
        """이벤트를 넣습니다. 큐가 차 있으면(느린 구독자) 비우고 resync를 넣습니다."""
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(make_event(RESYNC, {}) if event is not None else None)

    async def get(self) -> Optional[Event]:
        """다음 이벤트. None이면 허브가 닫혀 스트림을 끝냅니다."""
        return await self.queue.get()


class EventHub:
    """채널 하나를 구독해 접속한 구독자들에게 나눠 주는 허브 (프로세스당 하나)"""

    def __init__(
        self,
        redis_factory: Optional[Callable[[], Awaitable[redis.Redis]]] = None,
        max_clients: int = 1000,
        queue_size: int = 100,
        max_clients_per_owner: int = 0,
    ):
        self._redis_factory = redis_factory
        self.max_clients = max_clients
        self.queue_size = queue_size
        self.max_clients_per_owner = max_clients_per_owner
        self._per_owner: dict[str, int] = {}
        self._subscribers: set[Subscription] = set()
        self._task: Optional[asyncio.Task] = None
        self._closed = False

    @property
    def client_count(self) -> int:
        return len(self._subscribers)

    def subscribe(self, owner: Optional[str] = None) -> Subscription:
        """owner(IP 해시)를 주면 한 곳에서 동시 구독 자리를 모두 차지하지 못하게 셉니다."""
        if self._closed:
            raise HubFull("허브가 닫혔습니다.")
        if self.max_clients > 0 and len(self._subscribers) >= self.max_clients:
            raise HubFull("동시 구독 수 상한에 닿았습니다.")
        held = self._per_owner.get(owner, 0) if owner else 0
        if owner and 0 < self.max_clients_per_owner <= held:
            raise HubFull("한 곳의 동시 구독 수 상한에 닿았습니다.")
        sub = Subscription(self.queue_size, owner)
        self._subscribers.add(sub)
        if owner:
            self._per_owner[owner] = held + 1
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        """구독을 풉니다. 여러 번 불러도 괜찮습니다."""
        if sub not in self._subscribers:
            return
        self._subscribers.discard(sub)
        if sub.owner:
            left = self._per_owner.get(sub.owner, 0) - 1
            if left > 0:
                self._per_owner[sub.owner] = left
            else:
                self._per_owner.pop(sub.owner, None)

    def dispatch(self, event: Event) -> None:
        """받은 이벤트를 모든 구독자에게 나눠 줍니다."""
        for sub in list(self._subscribers):
            sub.offer(event)

    def handle_message(self, raw: Any) -> None:
        """Pub/Sub 메시지 하나를 읽어 나눠 줍니다. 잘못된 메시지는 버립니다."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            event = json.loads(raw)
        except (TypeError, ValueError, UnicodeDecodeError):
            logger.warning("읽을 수 없는 별 이벤트를 버렸습니다.")
            return
        if (
            not isinstance(event, dict)
            or event.get("type") not in EVENT_TYPES
            or not isinstance(event.get("data"), dict)
        ):
            logger.warning("형식이 맞지 않는 별 이벤트를 버렸습니다.")
            return
        self.dispatch(event)

    def start(self) -> None:
        if self._redis_factory is None or self._task is not None:
            return
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        """채널 구독 루프. 끊기면 잠시 뒤 다시 붙고, 구독자에게 resync를 보냅니다."""
        backoff = 1.0
        first = True
        while not self._closed:
            pubsub = None
            try:
                client = await self._redis_factory()
                pubsub = client.pubsub()
                await pubsub.subscribe(CHANNEL)
                if not first:
                    # 끊긴 동안 놓친 이벤트가 있을 수 있음
                    self.dispatch(make_event(RESYNC, {}))
                first = False
                backoff = 1.0
                while not self._closed:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                    if message and message.get("type") == "message":
                        self.handle_message(message.get("data"))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"별 이벤트 구독 끊김, {backoff:.0f}초 뒤 다시 연결: {type(e).__name__}")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.aclose()
                    except Exception:
                        pass

    async def stop(self) -> None:
        """허브를 닫고 모든 스트림을 끝냅니다."""
        self._closed = True
        for sub in list(self._subscribers):
            sub.offer(None)
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


async def sse_stream(
    sub: Subscription,
    hub: EventHub,
    heartbeat_seconds: float,
    is_disconnected: Callable[[], Awaitable[bool]],
    allow: Optional[Callable[[Event], Awaitable[bool]]] = None,
):
    """
    구독 큐를 SSE 문자열로 흘려보냅니다. 끝나면 구독을 풉니다.
    allow가 있으면 False를 돌려준 이벤트는 이 구독자에게 보내지 않습니다(차단 등).
    """
    try:
        # 끊기면 5초 뒤 다시 연결하도록 브라우저에 알려 줍니다.
        yield "retry: 5000\n\n"
        yield format_sse(make_event("ready", {}))
        while True:
            try:
                event = await asyncio.wait_for(sub.get(), timeout=heartbeat_seconds)
            except asyncio.TimeoutError:
                if await is_disconnected():
                    break
                # 프록시가 유휴 연결을 끊지 않도록 주석 한 줄을 보냅니다.
                yield ": ping\n\n"
                continue
            if event is None:
                break
            if allow is not None:
                try:
                    if not await allow(event):
                        continue
                except Exception as e:
                    logger.warning(f"이벤트 거르기 실패: {type(e).__name__}")
            yield format_sse(event)
    finally:
        hub.unsubscribe(sub)


_hub: Optional[EventHub] = None


def get_event_hub() -> EventHub:
    """FastAPI 의존성: 프로세스당 하나의 허브"""
    global _hub
    if _hub is None:
        from app.core.config import get_redis, get_settings

        settings = get_settings()
        _hub = EventHub(
            get_redis,
            settings.sse_max_clients,
            settings.sse_client_queue_size,
            settings.sse_max_clients_per_ip,
        )
    return _hub
