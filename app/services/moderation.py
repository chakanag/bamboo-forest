"""
글 모더레이션

별을 띄우기 전에 서버에서 검사합니다. 규칙은 서버에만 두어 웹·iOS·Android가 같은
기준을 씁니다.

검사 순서:
1. 개인정보 패턴: 전화번호, 주민등록번호, 이메일. 익명 서비스에서 남의 연락처가
   퍼지는 것을 막습니다.
2. 금칙어: 운영자가 관리자 화면에서 관리합니다(app/services/blocklist_store.py).
   띄어쓰기·기호를 끼워 넣어 피하는 것을 막으려고 비교 전에 공백과 기호를 지웁니다.
   목록은 프로세스 안에 캐시하고, 관리자가 바꾸면 Redis의 버전 값이 올라가 모든
   API 프로세스가 다음 글을 검사할 때 다시 읽습니다.
3. (선택) 분류 모델: MODERATION_PROVIDER로 고릅니다(기본 none). 로컬 LLM이나 경량
   모델을 붙이는 방법은 app/services/moderation_providers.py에 있습니다.

자해·자살 관련 글은 막지 않고 도움 기관 안내를 함께 돌려줍니다. 털어놓는 공간에서
글을 막으면 오히려 혼자 남게 될 수 있기 때문입니다. 다만 방법을 알려주는 글
(self-harm/instructions)은 막습니다.

거절된 글의 내용은 로그에 남기지 않습니다 (잊혀질 자유). 사유만 남깁니다.
"""

import re
import time
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional, Sequence

from loguru import logger

from app.core.config import Settings, get_settings
from app.services.blocklist_store import BlocklistStore
from app.services.moderation_providers import ModerationProvider, build_provider

# 관리자가 금칙어를 바꿀 때마다 1씩 올리는 Redis 키
BLOCKLIST_VERSION_KEY = "moderation:blocklist:version"

# 거절 사유 코드 (클라이언트가 문구를 고를 때 씁니다)
REASON_PERSONAL_INFO = "personal_info"
REASON_BLOCKED_WORD = "blocked_word"
REASON_UNSAFE = "unsafe"
REASON_UNAVAILABLE = "moderation_unavailable"

REASON_MESSAGES = {
    REASON_PERSONAL_INFO: "전화번호, 주민등록번호, 이메일 같은 개인정보는 별에 담을 수 없어요.",
    REASON_BLOCKED_WORD: "별에 담을 수 없는 표현이 있어요. 표현을 바꿔 다시 띄워 주세요.",
    REASON_UNSAFE: "다른 사람을 해치거나 불쾌하게 할 수 있는 내용이라 띄울 수 없어요.",
    REASON_UNAVAILABLE: "지금은 글을 검사할 수 없어요. 잠시 후 다시 시도해 주세요.",
}

# 자해·자살 관련 글에 함께 보여줄 안내 (보건복지부 자살예방상담전화, 24시간)
SUPPORT_MESSAGE = (
    "힘든 마음을 털어놓아 줘서 고마워요. 혼자 견디기 어렵다면 "
    "자살예방상담전화 109(24시간)에서 이야기를 들어줄 수 있어요."
)
SUPPORT_PHONE = "109"

# 분류 모델이 self-harm 계열로 분류하면 안내를 붙입니다 (instructions는 거절).
SUPPORT_CATEGORIES = {"self-harm", "self-harm/intent"}

# 분류 모델 없이도 안내를 띄울 수 있도록 가벼운 키워드 (공백 제거 후 비교)
SUPPORT_KEYWORDS = (
    "죽고싶",
    "죽고싶다",
    "살기싫",
    "자살",
    "자해",
    "목숨을끊",
    "사라지고싶",
    "그만살고싶",
)

# 개인정보 패턴
_PHONE = re.compile(
    r"(?<!\d)(?:\+?82[\s.-]?)?0?1[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"
    r"|(?<!\d)0(?:2|[3-6][1-5])[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"
)
_RRN = re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[\s-]?[1-8]\d{6}(?!\d)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# 비교 전에 지울 문자: 공백, 기호, 문장부호 (한글·영문·숫자만 남김)
_STRIP = re.compile(r"[^0-9a-z가-힣ㄱ-ㅎㅏ-ㅣ]+")


def normalize(text: str) -> str:
    """금칙어 비교용 정규화: 호환 문자 통일, 소문자, 공백·기호 제거"""
    text = unicodedata.normalize("NFKC", text).lower()
    return _STRIP.sub("", text)


@dataclass(frozen=True)
class SupportNotice:
    """자해·자살 관련 글에 함께 보여줄 도움 안내"""

    message: str = SUPPORT_MESSAGE
    phone: str = SUPPORT_PHONE


@dataclass(frozen=True)
class ModerationResult:
    allowed: bool
    reason: Optional[str] = None
    support: Optional[SupportNotice] = None

    @property
    def message(self) -> Optional[str]:
        return REASON_MESSAGES.get(self.reason) if self.reason else None


def _plain(text: str) -> str:
    """전각 숫자 같은 호환 문자를 통일하고, 눈에 보이지 않는 글자(폭 없는 공백 등)를 지웁니다."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def find_personal_info(text: str) -> bool:
    text = _plain(text)
    return bool(_PHONE.search(text) or _RRN.search(text) or _EMAIL.search(text))


def needs_support(normalized: str) -> bool:
    return any(k in normalized for k in SUPPORT_KEYWORDS)


class BlocklistUnavailable(Exception):
    """금칙어 목록을 한 번도 읽지 못했습니다."""


class BlocklistCache:
    """
    금칙어 목록 캐시 (프로세스당 하나)

    글을 검사할 때마다 Redis에서 버전 값 하나만 읽고, 버전이 바뀌었거나
    refresh_seconds가 지났을 때만 저장소에서 다시 읽습니다. 저장소를 읽지 못하면
    마지막으로 읽은 목록을 계속 씁니다.
    """

    def __init__(self, refresh_seconds: int, clock: Callable[[], float] = time.monotonic):
        self.refresh_seconds = refresh_seconds
        self._clock = clock
        self._words: Optional[tuple[str, ...]] = None
        self._version: Optional[str] = None
        self._loaded_at = 0.0

    def invalidate(self) -> None:
        self._words = None

    async def get(self, store: BlocklistStore, redis_client) -> tuple[str, ...]:
        version = self._version
        try:
            version = await redis_client.get(BLOCKLIST_VERSION_KEY)
        except Exception as e:
            logger.warning(f"금칙어 버전을 읽지 못했습니다: {type(e).__name__}")
        fresh = (
            self._words is not None
            and version == self._version
            and self._clock() - self._loaded_at < self.refresh_seconds
        )
        if fresh:
            return self._words
        try:
            stored = await store.active_words()
        except Exception as e:
            logger.error(f"금칙어 목록을 읽지 못했습니다: {type(e).__name__}")
            if self._words is None:
                raise BlocklistUnavailable() from e
            return self._words
        words = tuple(dict.fromkeys(w for w in (normalize(x) for x in stored) if w))
        self._words, self._version, self._loaded_at = words, version, self._clock()
        return words


async def bump_blocklist_version(redis_client) -> None:
    """금칙어가 바뀌었다고 모든 API 프로세스에 알립니다."""
    await redis_client.incr(BLOCKLIST_VERSION_KEY)


_UNSET = object()


class Moderator:
    """별 내용 검사기. 프로세스당 하나를 만들어 씁니다."""

    def __init__(self, settings: Settings, provider=_UNSET):
        self.settings = settings
        self.provider: Optional[ModerationProvider] = (
            build_provider(settings) if provider is _UNSET else provider
        )
        self.block_categories = {
            c.strip() for c in settings.moderation_block_categories.split(",") if c.strip()
        }
        self.blocklist = BlocklistCache(settings.moderation_blocklist_refresh_seconds)

    def check_local(self, text: str, blocklist: Sequence[str] = ()) -> ModerationResult:
        """비용 없는 서버 안 검사: 개인정보, 금칙어(정규화된 목록), 도움 안내 키워드"""
        if self.settings.moderation_block_personal_info and find_personal_info(text):
            return ModerationResult(False, REASON_PERSONAL_INFO)
        normalized = normalize(text)
        if any(word in normalized for word in blocklist):
            return ModerationResult(False, REASON_BLOCKED_WORD)
        support = SupportNotice() if needs_support(normalized) else None
        return ModerationResult(True, support=support)

    async def check(
        self, text: str, *, blocklist_store: BlocklistStore, redis_client
    ) -> ModerationResult:
        """별을 띄워도 되는지 검사합니다."""
        try:
            words = await self.blocklist.get(blocklist_store, redis_client)
        except BlocklistUnavailable:
            if self.settings.moderation_fail_closed:
                return ModerationResult(False, REASON_UNAVAILABLE)
            words = ()

        local = self.check_local(text, words)
        if not local.allowed or self.provider is None:
            return local

        try:
            flagged = await self.provider.classify(text)
        except Exception as e:
            logger.error(f"분류 모델({self.provider.name}) 호출 실패: {type(e).__name__}")
            if self.settings.moderation_fail_closed:
                return ModerationResult(False, REASON_UNAVAILABLE)
            return local

        blocked = flagged & self.block_categories
        if blocked:
            logger.info(f"모더레이션 거절: {sorted(blocked)}")
            return ModerationResult(False, REASON_UNSAFE)
        support = local.support
        if flagged & SUPPORT_CATEGORIES:
            support = SupportNotice()
        return ModerationResult(True, support=support)


@lru_cache()
def get_moderator() -> Moderator:
    """FastAPI 의존성: 프로세스당 하나의 검사기"""
    return Moderator(get_settings())
