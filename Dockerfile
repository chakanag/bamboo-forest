# SalStar API (FastAPI) 운영 이미지
# 빌드: docker build -t salstar-api .
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 운영 패키지만 설치합니다 (테스트·린트 도구는 requirements-dev.txt).
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

# 루트가 아닌 사용자로 실행하고, 영원히 남는 별 SQLite 파일은 /app/data 볼륨에 둡니다.
RUN useradd --create-home --uid 10001 salstar \
    && mkdir -p /app/data \
    && chown -R salstar:salstar /app/data
USER salstar
VOLUME ["/app/data"]

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# 워커 수는 WEB_CONCURRENCY로 바꿀 수 있습니다 (작은 서버는 1~2).
# 워커가 둘 이상이면 ANON_TOKEN_SECRET을 꼭 넣어야 워커끼리 토큰이 맞습니다.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-1} --log-level ${UVICORN_LOG_LEVEL:-info}"]
