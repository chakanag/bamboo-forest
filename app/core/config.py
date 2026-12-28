"""
애플리케이션 설정 및 의존성 주입 (Dependency Injection)

이 모듈은 환경 변수 설정, Redis 및 Supabase 클라이언트 초기화를 담당합니다.
"""

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Literal, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
import redis.asyncio as redis
from supabase import create_client

from loguru import logger


class Settings(BaseSettings):
    """
    애플리케이션 설정을 관리하는 Pydantic 모델

    환경 변수에서 값을 로드하며, 기본값을 제공합니다.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # 예전 .env에 남은 설정 키(예: RECOMMENDATION_EXTENSION_TTL)가 있어도 시작되도록 무시
        extra="ignore",
    )

    # FastAPI 설정
    app_name: str = "SalStar"
    app_version: str = "1.0.0"
    # 운영 기본값은 False. 개발할 때만 .env에서 DEBUG=True로 켭니다.
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000

    # Redis 설정
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None
    redis_max_connections: int = 50

    # Supabase 설정 (STAR_STORE_BACKEND=supabase일 때만 필요)
    supabase_url: Optional[str] = None
    supabase_key: Optional[str] = None
    supabase_service_role_key: Optional[str] = None

    # OpenAI 설정 (AI 태그 달기)
    # 비워 두면 AI 태그 달기가 꺼집니다(기본, 비용 없음). 실제 키를 넣으면 글마다 OpenAI를 부릅니다.
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"

    @property
    def ai_tagging_enabled(self) -> bool:
        """실제 OpenAI 키가 있을 때만 AI 태그 달기를 켭니다 (.env.example의 자리표시 값은 무시)."""
        key = (self.openai_api_key or "").strip()
        return bool(key) and not key.startswith("your_")

    # 별 수명 규칙 (밝기 점수)
    # 별은 post_default_ttl초 동안 살고, 1인 1회 조회·공감이 점수를 올립니다.
    # 점수 1점마다 star_seconds_per_point초씩 수명이 늘고(남은 수명은 star_max_ttl까지),
    # 점수가 star_permanent_score에 닿으면 영원히 남는 별이 되어 영구 저장소로 옮겨집니다.
    post_default_ttl: int = 600  # 10분
    star_view_points: int = 1
    star_recommend_points: int = 5
    star_seconds_per_point: int = 60
    star_max_ttl: int = 86400  # 남은 수명 상한 24시간
    star_permanent_score: int = 100
    report_blind_threshold: int = 50

    # 행성계·은하
    # 별에 이어 쓴 이야기(행성)는 따로 수명이 없고 부모 별과 함께 살고 함께 사라집니다.
    # 이야기를 쓰면 부모 별에 star_reply_points점, 이야기에 공감하면 star_reply_like_points점이
    # 오릅니다. 둘 다 한 사람이 별 하나에 한 번씩만 셉니다.
    # 이야기가 system_min_planets개 이상이면 행성계입니다. 행성계의 별지기(별을 띄운 사람과
    # 공감을 가장 많이 받은 이야기 system_keeper_replies개를 쓴 사람)가 다른 행성계에 잇기를
    # 요청하고, 그쪽 별지기가 받아들이면 선이 생깁니다. 선으로 이어진 행성계가
    # galaxy_min_systems개 이상이면 은하입니다.
    reply_max_per_star: int = 50
    star_reply_points: int = 3
    star_reply_like_points: int = 1
    system_min_planets: int = 3
    system_keeper_replies: int = 2
    galaxy_min_systems: int = 3
    galaxy_max_links_per_star: int = 6  # 별 하나에 걸 수 있는 선(이어진 선과 요청 중인 선)

    # 영원히 남는 별 저장소: sqlite(로컬 파일) 또는 supabase
    star_store_backend: Literal["sqlite", "supabase"] = "sqlite"
    star_store_sqlite_path: str = "data/stars.db"

    # 익명 토큰 서명 키. 비워 두면 서버가 켜질 때마다 새로 만들어 이전 토큰이 무효가 됩니다.
    # 운영에서는 반드시 길고 임의인 값을 넣으세요.
    anon_token_secret: Optional[str] = None
    # 프록시 한 대 뒤에서만 True: 그 프록시가 적은 X-Forwarded-For의 마지막 주소를 씁니다.
    trust_forwarded_for: bool = False

    # 속도 제한 (0이면 끔)
    rate_limit_token_per_hour: int = 20  # IP당 익명 토큰 발급
    rate_limit_token_per_day: int = 50  # IP당 익명 토큰 발급 (하루)
    rate_limit_post_per_minute: int = 3  # 익명 ID당 별 작성
    rate_limit_post_per_hour: int = 30  # 익명 ID당 별 작성
    rate_limit_post_ip_per_minute: int = 10  # IP당 별 작성
    rate_limit_reaction_per_minute: int = 60  # 익명 ID당 공감·신고
    rate_limit_reply_per_minute: int = 5  # 익명 ID당 이야기 쓰기
    rate_limit_reply_per_hour: int = 60  # 익명 ID당 이야기 쓰기
    rate_limit_reply_ip_per_minute: int = 15  # IP당 이야기 쓰기
    rate_limit_suggest_ip_per_minute: int = 30  # IP당 이어 볼 행성계 추천 (계산이 큰 요청)

    # 요청 본문 크기 상한(바이트). 글은 200자, 패스키 응답도 몇 KB라 넉넉합니다. 0이면 끔
    max_request_body_bytes: int = 65536

    # 같은 네트워크(IP)에서 한 별에 반영하는 반응 수 상한 (0이면 끔)
    # 익명 토큰을 여러 개 받아 한 사람이 별을 영원히 남기거나 블라인드하지 못하게 합니다.
    # 학교·회사처럼 IP를 여럿이 함께 쓰는 곳도 있어서 1보다 조금 크게 둡니다.
    # 넘으면 조회는 세지 않고, 공감·신고는 반영하지 않은 채 안내 문구를 돌려줍니다.
    reaction_ip_limit_view: int = 5
    reaction_ip_limit_recommend: int = 3
    reaction_ip_limit_report: int = 3
    reaction_ip_limit_reply: int = 3  # 이야기를 써서 부모 별을 밝히는 횟수 (이야기 쓰기는 막지 않음)
    reaction_ip_window: int = 604800  # 7일

    # 글 모더레이션 (별을 띄우기 전에 검사)
    # 개인정보 패턴과 금칙어(관리자 화면에서 관리) 검사는 항상 서버 안에서 합니다(비용 없음).
    # 그 뒤에 쓸 분류 모델을 고릅니다.
    # none: 분류 모델 없음 (기본)
    # http: 직접 띄운 분류 서버(로컬 LLM, 경량 모델 등)를 부릅니다. 계약은
    #       app/services/moderation_providers.py 참고
    moderation_provider: Literal["none", "http"] = "none"
    moderation_http_url: Optional[str] = None
    moderation_http_token: Optional[str] = None  # 분류 서버가 요구할 때만 (Bearer)
    moderation_http_timeout: float = 3.0
    # 분류 모델 호출이 실패하면 True: 거절, False: 서버 안 검사만 통과하면 허용
    moderation_fail_closed: bool = False
    # 이 카테고리에 걸리면 거절 (쉼표로 구분)
    moderation_block_categories: str = (
        "sexual,sexual/minors,hate,hate/threatening,harassment/threatening,"
        "violence/graphic,self-harm/instructions,illicit/violent"
    )
    # 개인정보(전화번호·주민등록번호·이메일) 패턴 차단
    moderation_block_personal_info: bool = True
    # 금칙어 목록을 저장소에서 다시 읽는 최대 간격(초). 관리자가 바꾸면 바로 다시 읽습니다.
    moderation_blocklist_refresh_seconds: int = 300

    @field_validator("moderation_provider", mode="before")
    @classmethod
    def _legacy_provider(cls, value):
        # 예전 설정값: local은 지금의 none과 같습니다.
        if isinstance(value, str) and value.strip().lower() == "local":
            return "none"
        if isinstance(value, str) and value.strip().lower() == "openai":
            raise ValueError(
                "OpenAI 글 검사는 빠졌어요. MODERATION_PROVIDER를 none 또는 http로 바꿔 주세요."
            )
        return value

    # 관리자 (금칙어 관리)
    # 비워 두거나 12자보다 짧으면 관리자 기능이 꺼집니다. 운영에서는 길고 임의인 값을 넣으세요.
    admin_password: Optional[str] = None
    admin_session_ttl: int = 43200  # 관리자 세션 12시간
    rate_limit_admin_login_per_hour: int = 10  # IP당 관리자 로그인 시도

    # 사람 확인 (Cloudflare Turnstile)
    # TURNSTILE_SECRET_KEY를 넣으면 익명 토큰을 받을 때 사람 확인을 거쳐야 합니다(기본 꺼짐).
    # 익명 토큰이 1인 1회 공감·신고·작성의 단위라서, 토큰 발급 한 곳만 막으면 모두 막힙니다.
    # 사이트 키는 브라우저에 보여도 되는 값이라 거절 응답에 담아 웹에 알려 줍니다.
    turnstile_site_key: Optional[str] = None
    turnstile_secret_key: Optional[str] = None
    turnstile_verify_url: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    turnstile_timeout: float = 5.0
    # 비워 두지 않으면 확인 결과의 hostname이 이 목록(쉼표 구분) 중 하나여야 합니다.
    turnstile_allowed_hostnames: str = ""

    @property
    def turnstile_enabled(self) -> bool:
        return bool(self.turnstile_secret_key and self.turnstile_site_key)

    @property
    def turnstile_hostnames(self) -> list[str]:
        return [h.strip().lower() for h in self.turnstile_allowed_hostnames.split(",") if h.strip()]

    # 클로즈드 베타
    # True면 익명 토큰을 처음 받을 때 초대 코드가 있어야 합니다. 토큰이 있어야 별 쓰기·공감·
    # 신고·의견 보내기를 할 수 있으므로, 토큰 발급 한 곳만 막으면 참여가 모두 막힙니다.
    # 둘러보기(목록·상세·별자리)는 코드 없이도 됩니다. 코드는 관리자 화면에서 만듭니다.
    beta_invite_required: bool = False
    # 초대 코드·의견을 두는 SQLite 파일 (별 저장소 백엔드와 상관없이 항상 SQLite)
    beta_store_sqlite_path: str = "data/beta.db"
    # 의견은 이 기간이 지나면 자동으로 지웁니다 (0이면 지우지 않음)
    feedback_retention_days: int = 90
    rate_limit_feedback_per_hour: int = 5  # 익명 ID당 의견 보내기
    rate_limit_feedback_ip_per_hour: int = 20  # IP당 의견 보내기
    # 익명 사용 통계(하루 단위 숫자)를 남겨 두는 기간
    metrics_retention_days: int = 400

    # 선택 가입 (패스키 + 복구 코드)
    # 이름·이메일을 받지 않습니다. 계정 데이터를 두는 SQLite 파일 (별 저장소 백엔드와 상관없음)
    account_store_sqlite_path: str = "data/accounts.db"
    # 가입을 여는 날(한국 시간, 예: 2027-03-01). 비워 두면 바로 엽니다. 로그인에는 영향이 없습니다.
    accounts_open_on: str = ""
    account_session_days: int = 180  # 이 기간 쓰지 않은 기기는 자동 로그아웃
    account_reauth_seconds: int = 600  # 탈퇴·패스키 바꾸기 전에 다시 확인하는 간격
    # 패스키가 묶이는 도메인(https:// 없이). 바꾸면 이미 만든 패스키를 못 쓰게 됩니다.
    passkey_rp_id: str = "localhost"
    # 패스키 요청을 보내도 되는 출처 (쉼표 구분). 안드로이드 앱은 android:apk-key-hash:... 를 더합니다.
    passkey_origins: str = "http://localhost:3000"
    passkey_challenge_ttl: int = 300
    rate_limit_signup_ip_per_day: int = 20  # IP당 가입
    rate_limit_login_ip_per_10min: int = 60  # IP당 패스키 확인 시도
    rate_limit_recovery_ip_per_hour: int = 10  # IP당 복구 코드 입력
    rate_limit_my_stars_per_minute: int = 30  # 익명 ID당 내 별 보기

    @field_validator("accounts_open_on")
    @classmethod
    def _check_open_day(cls, value: str) -> str:
        value = value.strip()
        if value:
            date.fromisoformat(value)  # 잘못 적으면 서버가 켜질 때 바로 알 수 있게
        return value

    @property
    def signup_open(self) -> bool:
        if not self.accounts_open_on:
            return True
        today = datetime.now(timezone(timedelta(hours=9))).date()
        return today >= date.fromisoformat(self.accounts_open_on)

    @property
    def passkey_origin_list(self) -> list[str]:
        return [o.strip() for o in self.passkey_origins.split(",") if o.strip()]

    # 실시간 갱신 (SSE)
    sse_heartbeat_seconds: int = 15  # 연결 유지용 빈 메시지 간격
    sse_max_clients: int = 1000  # 프로세스당 동시 구독 수 상한
    sse_max_clients_per_ip: int = 50  # IP당 동시 구독 수 상한 (0이면 끔)
    sse_client_queue_size: int = 100  # 느린 구독자에게 쌓아 둘 이벤트 수
    rate_limit_stream_per_minute: int = 30  # IP당 구독 연결 시도

    # 로깅 설정
    log_level: str = "INFO"

    # CORS 설정
    allowed_origins: str = "http://localhost:3000,http://localhost:8000,http://localhost:8080"

    @property
    def allowed_origins_list(self) -> list[str]:
        """CORS 허용 오리진을 리스트로 변환"""
        return [origin.strip() for origin in self.allowed_origins.split(",")]

    @property
    def redis_url(self) -> str:
        """Redis 연결 URL 생성"""
        if self.redis_password:
            return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/{self.redis_db}"
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache()
def get_settings() -> Settings:
    """
    캐시된 설정 인스턴스 반환 (Singleton 패턴)

    Returns:
        Settings: 애플리케이션 설정 인스턴스
    """
    return Settings()


# Redis 연결 풀 (전역 Singleton)
_redis_pool: Optional[redis.ConnectionPool] = None


async def get_redis_pool() -> redis.ConnectionPool:
    """
    Redis 연결 풀 생성 및 반환 (Singleton)

    전역으로 하나의 연결 풀을 재사용하여 연결 리소스를 효율적으로 관리합니다.

    Returns:
        redis.ConnectionPool: Redis 연결 풀 인스턴스
    """
    global _redis_pool

    if _redis_pool is None:
        settings = get_settings()
        _redis_pool = redis.ConnectionPool.from_url(
            settings.redis_url,
            max_connections=settings.redis_max_connections,
            socket_timeout=5,
            socket_connect_timeout=5,
            encoding="utf-8",
            decode_responses=True,
            health_check_interval=30,
        )
        logger.info("Redis 연결 풀 생성됨")

    return _redis_pool


async def get_redis() -> redis.Redis:
    """
    FastAPI Dependency Injection 용 Redis 클라이언트

    각 요청마다 연결 풀에서 연결을 가져와 사용합니다.

    Returns:
        redis.Redis: 비동기 Redis 클라이언트
    """
    pool = await get_redis_pool()
    return redis.Redis(connection_pool=pool)


# Supabase 클라이언트 (전역 Singleton)
_supabase_client = None


def get_supabase_client():
    """
    Supabase 클라이언트 생성 및 반환 (Singleton)

    Returns:
        supabase.Client: Supabase 동기 클라이언트
    """
    global _supabase_client

    if _supabase_client is None:
        settings = get_settings()
        _supabase_client = create_client(settings.supabase_url, settings.supabase_key)
        logger.info("Supabase 클라이언트 초기화됨")

    return _supabase_client


async def close_connections():
    """
    애플리케이션 종료 시 연결 정리

    Redis 연결 풀을 닫고 리소스를 해제합니다.
    """
    global _redis_pool

    if _redis_pool is not None:
        await _redis_pool.aclose()
        _redis_pool = None
        logger.info("Redis 연결 풀 닫힘")


# 로거 설정
logger.remove()
logger.add(
    sink=lambda msg: print(msg, end=""),
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>",
    level=get_settings().log_level,
    # 오류 기록에 변수 값(글 내용, 익명 ID, 토큰)이 찍히지 않게 합니다.
    diagnose=False,
)
