"""
글 모더레이션

별을 띄우기 전에 서버에서 검사합니다. 규칙은 서버에만 두어 웹·iOS·Android가 같은
기준을 씁니다.

검사 순서:
1. 개인정보 패턴: 전화번호, 주민등록번호, 이메일. 익명 서비스에서 남의 연락처가
   퍼지는 것을 막습니다.
2. 금칙어: 파일(한 줄에 하나)로 관리합니다. 띄어쓰기·기호를 끼워 넣어 피하는 것을
   막으려고 비교 전에 공백과 기호를 지웁니다.
3. (선택) OpenAI moderation API: MODERATION_PROVIDER=openai일 때만 호출합니다.

자해·자살 관련 글은 막지 않고 도움 기관 안내를 함께 돌려줍니다. 털어놓는 공간에서
글을 막으면 오히려 혼자 남게 될 수 있기 때문입니다. 다만 방법을 알려주는 글
(self-harm/instructions)은 막습니다.

거절된 글의 내용은 로그에 남기지 않습니다 (잊혀질 자유). 사유만 남깁니다.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from loguru import logger
from openai import AsyncOpenAI

from app.core.config import Settings, get_settings

DEFAULT_BLOCKLIST_PATH = Path(__file__).resolve().parent.parent / "core" / "blocked_words.txt"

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

# OpenAI가 self-harm 계열로 분류하면 안내를 붙입니다 (instructions는 거절).
SUPPORT_CATEGORIES = {"self-harm", "self-harm/intent"}

# OpenAI 모듈 없이도 안내를 띄울 수 있도록 가벼운 키워드 (공백 제거 후 비교)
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


def load_blocklist(path: Optional[str]) -> tuple[str, ...]:
    """금칙어 파일을 읽어 정규화한 목록을 돌려줍니다. 파일이 없으면 빈 목록입니다."""
    file = Path(path) if path else DEFAULT_BLOCKLIST_PATH
    try:
        lines = file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        logger.warning(f"금칙어 파일이 없어 금칙어 검사를 건너뜁니다: {file}")
        return ()
    words = []
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        word = normalize(line)
        if word and word not in words:
            words.append(word)
    return tuple(words)


def find_personal_info(text: str) -> bool:
    return bool(_PHONE.search(text) or _RRN.search(text) or _EMAIL.search(text))


def needs_support(normalized: str) -> bool:
    return any(k in normalized for k in SUPPORT_KEYWORDS)


def openai_category_names(categories: object) -> set[str]:
    """OpenAI 응답의 categories에서 걸린 카테고리 이름(슬래시 표기)만 모읍니다."""
    if hasattr(categories, "model_dump"):
        data = categories.model_dump(by_alias=True)
    elif isinstance(categories, dict):
        data = categories
    else:
        return set()
    names = set()
    for key, flagged in data.items():
        if flagged:
            # 파이썬 필드 이름(self_harm_intent)도 슬래시 표기(self-harm/intent)로 맞춥니다.
            names.add(_alias(key))
    return names


_ALIASES = {
    "harassment_threatening": "harassment/threatening",
    "hate_threatening": "hate/threatening",
    "illicit_violent": "illicit/violent",
    "self_harm": "self-harm",
    "self_harm_instructions": "self-harm/instructions",
    "self_harm_intent": "self-harm/intent",
    "sexual_minors": "sexual/minors",
    "violence_graphic": "violence/graphic",
}


def _alias(key: str) -> str:
    return _ALIASES.get(key, key)


class Moderator:
    """별 내용 검사기. 프로세스당 하나를 만들어 씁니다."""

    def __init__(self, settings: Settings, client: Optional[AsyncOpenAI] = None):
        self.settings = settings
        self.blocklist = load_blocklist(settings.moderation_blocklist_path)
        self.block_categories = {
            c.strip() for c in settings.moderation_block_categories.split(",") if c.strip()
        }
        self._client = client

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(api_key=self.settings.openai_api_key)
        return self._client

    def check_local(self, text: str) -> ModerationResult:
        """비용 없는 로컬 검사: 개인정보, 금칙어, 도움 안내 키워드"""
        if self.settings.moderation_block_personal_info and find_personal_info(text):
            return ModerationResult(False, REASON_PERSONAL_INFO)
        normalized = normalize(text)
        if any(word in normalized for word in self.blocklist):
            return ModerationResult(False, REASON_BLOCKED_WORD)
        support = SupportNotice() if needs_support(normalized) else None
        return ModerationResult(True, support=support)

    async def check(self, text: str) -> ModerationResult:
        """별을 띄워도 되는지 검사합니다."""
        local = self.check_local(text)
        if not local.allowed or self.settings.moderation_provider != "openai":
            return local

        try:
            response = await self.client.moderations.create(
                model=self.settings.moderation_openai_model, input=text
            )
            flagged = set()
            for result in response.results:
                flagged |= openai_category_names(result.categories)
        except Exception as e:
            logger.error(f"OpenAI 모더레이션 호출 실패: {type(e).__name__}")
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
