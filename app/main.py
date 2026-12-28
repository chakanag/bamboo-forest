"""
FastAPI 애플리케이션 엔트리 포인트

애플리케이션 초기화, 라우터 등록, 미들웨어 설정을 담당합니다.
"""

import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.deps import get_account_store, get_beta_store, get_star_store
from app.api.endpoints.account import me_router, router as account_router
from app.api.endpoints.admin import router as admin_router
from app.api.endpoints.admin_beta import router as admin_beta_router
from app.api.endpoints.auth import router as auth_router
from app.api.endpoints.blocks import router as blocks_router
from app.api.endpoints.feedback import router as feedback_router
from app.api.endpoints.posts import router as posts_router
from app.api.endpoints.systems import router as systems_router
from app.core.body_limit import BodyLimitMiddleware
from app.core.config import get_settings, close_connections, logger
from app.core.error_metrics import ErrorMetricsMiddleware, count_error, resolve_redis
from app.core.security_headers import SecurityHeadersMiddleware
from app.api.endpoints.stream import router as stream_router
from app.schemas.beta import HealthStatus
from app.services import account_erase, events, metrics, star_systems
from app.services.lifecycle import migrate_promoted
from app.services.redis_service import RedisService
from app.core.config import get_redis

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    애플리케이션 라이프사이클 관리

    Startup: 백그라운드 작업 시작
    Shutdown: 연결 정리
    """
    # Startup
    logger.info(f"{settings.app_name} v{settings.app_version} 시작됨")

    # 인덱스 정리 작업 시작 (백그라운드 코루틴)
    redis_client = await get_redis()
    redis_service = RedisService(redis_client)
    star_store = get_star_store()
    beta_store = get_beta_store()
    account_store = get_account_store()

    # 실시간 이벤트 허브: Redis 채널을 한 번 구독해 SSE 구독자들에게 나눠 줍니다.
    hub = events.get_event_hub()
    hub.start()

    async def cleanup_task():
        """
        주기적 정리: 만료 인덱스 정리(+소멸 이벤트) + 영구 승격된 별 저장(실패분 재시도)
        + 탈퇴한 사람의 흔적 지우기 마무리
        + 보관 기간이 지난 의견과 오래 안 쓴 로그인 지우기(한 시간에 한 번)
        """
        last_purge = 0.0
        while True:
            try:
                faded = await redis_service.cleanup_expired_indexes()
                links_changed = False
                for post_id in faded:
                    await events.publish(redis_client, events.STAR_FADED, {"id": post_id})
                    # 사라진 별에 걸린 행성계 사이의 선도 함께 지웁니다.
                    links_changed |= await star_systems.remove_links_of(redis_client, post_id)
                if links_changed:
                    await events.publish(redis_client, events.COSMOS_UPDATED, {})
                if faded:
                    await metrics.record(redis_client, "faded", amount=len(faded))
            except Exception as e:
                logger.error(f"인덱스 정리 실패: {str(e)}")
            try:
                await migrate_promoted(redis_service, star_store)
            except Exception as e:
                logger.error(f"영구 승격 처리 실패: {str(e)}")
            try:
                # 탈퇴 직후에 한 번 지우고, 그사이 저장소로 옮겨지던 별까지 여기서 한 번 더 지웁니다.
                await account_erase.finish_pending(redis_client, star_store, account_store)
            except Exception as e:
                logger.error(f"탈퇴한 사람의 흔적 지우기 실패, 다음 주기에 다시 시도: {str(e)}")
            if time.monotonic() - last_purge > 3600:
                last_purge = time.monotonic()
                try:
                    removed = await beta_store.purge_feedback(settings.feedback_retention_days)
                    if removed:
                        logger.info(f"보관 기간이 지난 의견 {removed}개를 지웠습니다.")
                except Exception as e:
                    logger.error(f"의견 정리 실패: {str(e)}")
                try:
                    await account_store.purge_sessions()
                except Exception as e:
                    logger.error(f"오래된 로그인 정리 실패: {str(e)}")
            await asyncio.sleep(30)  # 30초마다 실행

    # 백그라운드 작업 시작
    cleanup_task_obj = asyncio.create_task(cleanup_task())

    yield

    # Shutdown
    logger.info("애플리케이션 종료 중...")
    await hub.stop()
    cleanup_task_obj.cancel()
    try:
        await cleanup_task_obj
    except asyncio.CancelledError:
        pass
    await close_connections()
    logger.info("연결 정리 완료")


# FastAPI 애플리케이션 생성
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="SalStar(살별): 관심받은 별은 남고 잊힌 별은 사라지는 익명 SNS API",
    lifespan=lifespan,
)

# CORS 미들웨어 설정
# 개발(debug) 환경: 모든 오리진 허용 (로컬 프론트 개발 서버 포트가 매번 다를 수 있음)
# 프로덕션: .env의 ALLOWED_ORIGINS만 허용
# 인증은 Authorization 헤더(Bearer)로만 하고 쿠키를 쓰지 않으므로 credentials는 끕니다.
# 먼저 더한 미들웨어가 안쪽입니다. 413 응답에도 CORS·보안 헤더가 붙도록 맨 안쪽에 둡니다.
app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
_cors_origins = ["*"] if settings.debug else settings.allowed_origins_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(ErrorMetricsMiddleware)


# 예외 처리 (전역 에러 핸들러)
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """
    전역 예외 핸들러

    처리되지 않은 예외를 캐치하여 적절한 형식으로 응답합니다.
    """
    logger.opt(exception=exc).error("처리되지 않은 예외: {}", type(exc).__name__)
    await count_error(request.scope, type(exc).__name__)

    return JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_SERVER_ERROR",
            "message": "서버 내부 오류가 발생했습니다.",
            "detail": str(exc) if settings.debug else None,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """요청 모양이 틀렸을 때의 422. 보낸 값(비밀번호·복구 코드일 수 있음)은 되돌려 보내지 않습니다."""
    errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


# 라우터 등록
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(me_router)
app.include_router(posts_router)
app.include_router(systems_router)
app.include_router(stream_router)
app.include_router(admin_router)
app.include_router(admin_beta_router)
app.include_router(feedback_router)
app.include_router(blocks_router)


# 헬스 체크 엔드포인트
@app.get("/health")
async def health_check():
    """
    헬스 체크

    애플리케이션 상태를 확인합니다.
    """
    return {
        "status": "healthy",
        "app_name": settings.app_name,
        "version": settings.app_version,
    }


@app.get(
    "/api/v1/health",
    response_model=HealthStatus,
    responses={503: {"model": HealthStatus, "description": "저장소 중 하나에 문제가 있음"}},
)
async def deep_health_check(request: Request):
    """
    바깥에서 보는 상태 확인 (가동 감시용)

    Redis와 저장소(영원히 남는 별, 베타, 계정)가 응답하는지 봅니다. 문제가 있으면 503입니다.
    어디가 왜 실패했는지 자세한 내용은 서버 로그에만 남깁니다.
    """
    checks: dict[str, str] = {}
    try:
        redis_client = await resolve_redis(request.app)
        await asyncio.wait_for(redis_client.ping(), timeout=3)
        checks["redis"] = "ok"
    except Exception as e:
        logger.error(f"상태 확인: Redis 실패 ({type(e).__name__})")
        checks["redis"] = "fail"
    try:
        overrides = request.app.dependency_overrides
        store = overrides.get(get_star_store, get_star_store)()
        await asyncio.wait_for(store.list_stars(1, 1), timeout=3)
        beta = overrides.get(get_beta_store, get_beta_store)()
        await asyncio.wait_for(beta.ping(), timeout=3)
        accounts = overrides.get(get_account_store, get_account_store)()
        await asyncio.wait_for(accounts.ping(), timeout=3)
        checks["database"] = "ok"
    except Exception as e:
        logger.error(f"상태 확인: 저장소 실패 ({type(e).__name__})")
        checks["database"] = "fail"
    ok = all(v == "ok" for v in checks.values())
    body = HealthStatus(status="ok" if ok else "degraded", checks=checks)
    return JSONResponse(status_code=200 if ok else 503, content=body.model_dump())


# 루트 엔드포인트
@app.get("/")
async def root():
    """
    루트 엔드포인트

    API 기본 정보를 반환합니다.
    """
    return {
        "message": "SalStar API",
        "version": settings.app_version,
        "docs": "/docs",
        "health": "/health",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )
