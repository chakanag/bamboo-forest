#!/usr/bin/env bash
# =============================================================================
#  salstar.sh — SalStar 프로젝트 통합 관리 스크립트
#  마음도 지워질 자유가 있다.
#
#  사용법:
#    ./salstar.sh <command> [target]
#
#  Commands : start | stop | restart | status | logs | build | setup
#  Targets  : all | redis | api
# =============================================================================

set -euo pipefail

# ── 경로 설정 ──────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
VENV_DIR="$PROJECT_ROOT/venv"
PIDS_DIR="$PROJECT_ROOT/.pids"
LOGS_DIR="$PROJECT_ROOT/.logs"
COMPOSE_FILE="$PROJECT_ROOT/docker-compose.yml"

mkdir -p "$PIDS_DIR" "$LOGS_DIR"

# ── 색상 / 아이콘 ──────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
CYAN='\033[0;36m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

# ── 로그 헬퍼 ─────────────────────────────────────────────────────────────────
log_ok()      { echo -e "  ${GREEN}✓${NC}  $*"; }
log_info()    { echo -e "  ${BLUE}›${NC}  $*"; }
log_warn()    { echo -e "  ${YELLOW}⚠${NC}  $*"; }
log_error()   { echo -e "  ${RED}✗${NC}  $*" >&2; }
log_header()  {
  echo ""
  echo -e "${PURPLE}${BOLD}  ▸ $*${NC}"
  echo -e "${DIM}  $(printf '─%.0s' {1..48})${NC}"
}

# ── PID 파일 헬퍼 ─────────────────────────────────────────────────────────────
pid_file() { echo "$PIDS_DIR/$1.pid"; }
log_file()  { echo "$LOGS_DIR/$1.log"; }

is_running() {
  local f; f="$(pid_file "$1")"
  [[ -f "$f" ]] || return 1
  local pid; pid="$(cat "$f")"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

get_pid() { cat "$(pid_file "$1")" 2>/dev/null || echo ""; }

# 프로세스 그룹까지 종료 (macOS / Linux 공통)
kill_proc() {
  local pid="$1"
  # 자식 프로세스 먼저 종료
  pkill -P "$pid" 2>/dev/null || true
  sleep 0.3
  kill "$pid" 2>/dev/null || true
  # 남아있으면 강제 종료
  sleep 1
  kill -9 "$pid" 2>/dev/null || true
}

# ═══════════════════════════════════════════════════════════════════════════════
#  REDIS (docker-compose)
# ═══════════════════════════════════════════════════════════════════════════════

redis_is_running() {
  docker compose -f "$COMPOSE_FILE" ps redis 2>/dev/null \
    | grep -qE "running|Up" 2>/dev/null
}

redis_start() {
  log_header "Redis"
  if redis_is_running; then
    log_ok "Redis 이미 실행 중 (port 6379)"
    return 0
  fi
  if ! command -v docker &>/dev/null; then
    log_error "Docker가 설치되지 않았습니다"
    return 1
  fi
  docker compose -f "$COMPOSE_FILE" up -d redis 2>&1 \
    | grep -v "^#" | sed 's/^/  /' || true
  sleep 1
  if redis_is_running; then
    log_ok "Redis 시작됨 (port 6379)"
  else
    log_error "Redis 시작 실패. docker logs bamboo-forest-redis 확인"
    return 1
  fi
}

redis_stop() {
  log_header "Redis"
  if ! redis_is_running; then
    log_warn "Redis가 실행 중이 아닙니다"
    return 0
  fi
  docker compose -f "$COMPOSE_FILE" stop redis 2>&1 | sed 's/^/  /' || true
  log_ok "Redis 중지됨"
}

redis_restart() {
  log_header "Redis"
  docker compose -f "$COMPOSE_FILE" restart redis 2>&1 | sed 's/^/  /' || true
  log_ok "Redis 재기동됨"
}

redis_status() {
  if redis_is_running; then
    # ping 체크
    local pong
    pong="$(docker exec bamboo-forest-redis redis-cli ping 2>/dev/null || echo "ERR")"
    if [[ "$pong" == "PONG" ]]; then
      printf "  ${GREEN}●${NC} ${BOLD}Redis${NC}   running  :6379  ${DIM}(PONG ok)${NC}\n"
    else
      printf "  ${YELLOW}●${NC} ${BOLD}Redis${NC}   running  :6379  ${DIM}(ping failed)${NC}\n"
    fi
  else
    printf "  ${RED}●${NC} ${BOLD}Redis${NC}   stopped\n"
  fi
}

redis_logs() {
  docker compose -f "$COMPOSE_FILE" logs -f --tail=80 redis
}

# ═══════════════════════════════════════════════════════════════════════════════
#  API (FastAPI + uvicorn — venv 격리)
# ═══════════════════════════════════════════════════════════════════════════════

_check_venv() {
  if [[ ! -f "$VENV_DIR/bin/activate" ]]; then
    log_error "venv가 없습니다. 먼저 실행: ./salstar.sh setup api"
    return 1
  fi
}

api_start() {
  log_header "API (FastAPI)"
  if is_running api; then
    log_ok "API 이미 실행 중 (PID: $(get_pid api), port: 8000)"
    return 0
  fi
  _check_venv || return 1

  # .env 필수 키 사전 검증
  if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
    log_error ".env 파일이 없습니다. .env.example 을 복사하여 설정하세요"
    return 1
  fi
  local missing=()
  for key in SUPABASE_URL SUPABASE_KEY OPENAI_API_KEY; do
    local val; val="$(grep -E "^${key}=" "$PROJECT_ROOT/.env" | cut -d= -f2- | xargs)"
    [[ -z "$val" || "$val" == "your_"* ]] && missing+=("$key")
  done
  if (( ${#missing[@]} > 0 )); then
    log_error ".env 에 다음 키 값이 비어있습니다: ${missing[*]}"
    log_info ".env 파일을 열어 값을 채워주세요"
    return 1
  fi

  # Redis 연결 사전 확인
  if ! redis_is_running; then
    log_warn "Redis가 실행 중이 아닙니다 — 먼저 시작합니다"
    redis_start || return 1
    sleep 1
  fi

  cd "$PROJECT_ROOT"
  # venv 내에서만 실행 — 시스템 환경변수 등록 없음
  local log_f; log_f="$(log_file api)"
  : > "$log_f"  # 로그 초기화
  (
    source "$VENV_DIR/bin/activate"
    nohup python -m uvicorn app.main:app \
      --host 0.0.0.0 \
      --port 8000 \
      --reload \
      >> "$log_f" 2>&1 &
    echo $! > "$(pid_file api)"
  )

  # 기동 확인 — health endpoint 응답까지 대기 (최대 10초)
  log_info "기동 확인 중..."
  local i=0
  while (( i < 10 )); do
    sleep 1; (( i++ ))
    # 프로세스 살아있는지 + health 응답 오는지 모두 확인
    if is_running api && curl -sf --max-time 1 http://localhost:8000/health &>/dev/null; then
      log_ok "API 시작됨 (PID: $(get_pid api), port: 8000)"
      log_info "Swagger : http://localhost:8000/docs"
      log_info "Health  : http://localhost:8000/health"
      return 0
    fi
    # 프로세스가 이미 죽었으면 즉시 실패 처리
    if ! is_running api && (( i >= 3 )); then
      break
    fi
  done

  log_error "API 시작 실패. 최근 로그:"
  tail -20 "$log_f" | sed 's/^/    /' >&2
  log_info "전체 로그: ./salstar.sh logs api"
  rm -f "$(pid_file api)"
  return 1
}

api_stop() {
  log_header "API (FastAPI)"
  local pid_f; pid_f="$(pid_file api)"
  if ! is_running api; then
    log_warn "API가 실행 중이 아닙니다"
    rm -f "$pid_f"
    return 0
  fi
  local pid; pid="$(get_pid api)"
  kill_proc "$pid"
  rm -f "$pid_f"
  log_ok "API 중지됨"
}

api_restart() {
  api_stop
  sleep 1
  api_start
}

api_status() {
  if is_running api; then
    local pid; pid="$(get_pid api)"
    # health endpoint 체크
    local health
    health="$(curl -sf --max-time 2 http://localhost:8000/health 2>/dev/null \
      | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d.get("status","?"))' \
      2>/dev/null || echo "unreachable")"
    printf "  ${GREEN}●${NC} ${BOLD}API${NC}     running  :8000  ${DIM}(health: %s, PID: %s)${NC}\n" \
      "$health" "$pid"
  else
    printf "  ${RED}●${NC} ${BOLD}API${NC}     stopped\n"
  fi
}

api_logs() {
  local f; f="$(log_file api)"
  if [[ ! -f "$f" ]]; then
    log_warn "로그 파일이 없습니다: $f"
    return 1
  fi
  log_info "API 로그 스트림 (Ctrl+C 로 종료)"
  echo ""
  tail -n 50 -f "$f"
}

api_build() {
  log_header "API — 의존성 설치 (venv)"
  if [[ ! -f "$VENV_DIR/bin/activate" ]]; then
    log_info "venv 생성 중..."
    python3 -m venv "$VENV_DIR"
    log_ok "venv 생성됨: $VENV_DIR"
  fi
  (
    source "$VENV_DIR/bin/activate"
    pip install --upgrade pip --quiet
    pip install -r "$PROJECT_ROOT/requirements-dev.txt" --quiet
  )
  log_ok "Python 의존성 설치 완료"
  log_info "venv 경로: $VENV_DIR  (시스템 환경변수 미등록)"
}

# ═══════════════════════════════════════════════════════════════════════════════
#  STATUS DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

show_status() {
  echo ""
  echo -e "${PURPLE}${BOLD}┌────────────────────────────────────────────────┐${NC}"
  echo -e "${PURPLE}${BOLD}│  SalStar — 서비스 현황                         │${NC}"
  echo -e "${PURPLE}${BOLD}│  잠깐이었어도 진심이야.                         │${NC}"
  echo -e "${PURPLE}${BOLD}└────────────────────────────────────────────────┘${NC}"
  echo ""
  redis_status
  api_status
  echo ""
  echo -e "${DIM}  로그 디렉터리 : $LOGS_DIR${NC}"
  echo -e "${DIM}  PID 디렉터리  : $PIDS_DIR${NC}"
  echo ""
}

# ═══════════════════════════════════════════════════════════════════════════════
#  SETUP (초기 환경 구성)
# ═══════════════════════════════════════════════════════════════════════════════

setup_all() {
  log_header "초기 환경 구성"
  echo ""
  log_info "1/2  Python venv 및 의존성 설치..."
  api_build
  echo ""
  log_info "2/2  .env 파일 확인..."
  if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
    log_warn ".env 파일이 없습니다"
    if [[ -f "$PROJECT_ROOT/.env.example" ]]; then
      cp "$PROJECT_ROOT/.env.example" "$PROJECT_ROOT/.env"
      log_ok ".env.example → .env 복사됨 (값을 직접 입력하세요)"
    else
      log_warn ".env.example도 없습니다. 수동으로 .env 파일을 생성하세요"
    fi
  else
    log_ok ".env 파일 존재"
  fi
  echo ""
  log_ok "초기 설정 완료"
  echo ""
  echo -e "  다음 단계:"
  echo -e "    ${CYAN}./salstar.sh start all${NC}    # 전체 서비스 시작"
  echo -e "    ${CYAN}./salstar.sh status${NC}       # 상태 확인"
}

# ═══════════════════════════════════════════════════════════════════════════════
#  HELP
# ═══════════════════════════════════════════════════════════════════════════════

show_help() {
  cat <<EOF

${PURPLE}${BOLD}  SalStar 프로젝트 관리 스크립트${NC}
  마음도 지워질 자유가 있다.

${BOLD}  사용법:${NC}
    $(basename "$0") <command> [target]

${BOLD}  Commands:${NC}

    ${CYAN}start${NC}   [target]   서비스 시작
    ${CYAN}stop${NC}    [target]   서비스 중지
    ${CYAN}restart${NC} [target]   서비스 재기동
    ${CYAN}status${NC}             전체 상태 대시보드
    ${CYAN}logs${NC}    <target>   로그 실시간 스트림
    ${CYAN}build${NC}   [target]   빌드 실행
    ${CYAN}setup${NC}              초기 환경 구성 (venv + .env)

${BOLD}  Targets:${NC}

    ${GREEN}all${NC}      전체 (순서 보장: redis → api)
    ${GREEN}redis${NC}    Redis DB     (docker-compose)
    ${GREEN}api${NC}      FastAPI 백엔드  (venv + uvicorn)

${BOLD}  예시:${NC}

    $(basename "$0") setup              # 최초 환경 구성
    $(basename "$0") start all         # 전체 서비스 시작
    $(basename "$0") status            # 상태 확인
    $(basename "$0") stop api          # API만 중지
    $(basename "$0") restart redis     # Redis 재기동
    $(basename "$0") logs api          # API 로그 실시간 확인
    $(basename "$0") build api         # Python 의존성 재설치

${BOLD}  환경 정보:${NC}

    venv     : $VENV_DIR
    로그      : $LOGS_DIR/
    PID      : $PIDS_DIR/

  ${DIM}⚑  venv는 시스템 환경변수에 등록되지 않습니다 (격리 실행)${NC}

EOF
}

# ═══════════════════════════════════════════════════════════════════════════════
#  메인 라우터
# ═══════════════════════════════════════════════════════════════════════════════

CMD="${1:-help}"
TARGET="${2:-all}"

case "$CMD" in

  # ── start ─────────────────────────────────────────────────────────────────
  start)
    case "$TARGET" in
      all)
        redis_start
        sleep 1
        api_start
        ;;
      redis) redis_start ;;
      api)   api_start ;;
      *)     log_error "알 수 없는 타겟: $TARGET"; show_help; exit 1 ;;
    esac
    ;;

  # ── stop ──────────────────────────────────────────────────────────────────
  stop)
    case "$TARGET" in
      all)
        api_stop
        redis_stop
        ;;
      redis) redis_stop ;;
      api)   api_stop ;;
      *)     log_error "알 수 없는 타겟: $TARGET"; show_help; exit 1 ;;
    esac
    ;;

  # ── restart ───────────────────────────────────────────────────────────────
  restart)
    case "$TARGET" in
      all)
        api_stop; redis_stop
        sleep 1
        redis_start
        sleep 1
        api_start
        ;;
      redis) redis_restart ;;
      api)   api_restart ;;
      *)     log_error "알 수 없는 타겟: $TARGET"; show_help; exit 1 ;;
    esac
    ;;

  # ── status ────────────────────────────────────────────────────────────────
  status) show_status ;;

  # ── logs ──────────────────────────────────────────────────────────────────
  logs)
    case "$TARGET" in
      redis) redis_logs ;;
      api)   api_logs ;;
      all)
        log_info "전체 로그: tail -f $LOGS_DIR/*.log"
        tail -f "$LOGS_DIR"/*.log 2>/dev/null \
          || log_warn "로그 파일이 없습니다. 서비스를 먼저 시작하세요"
        ;;
      *)
        log_error "logs 타겟: redis | api | all"
        exit 1
        ;;
    esac
    ;;

  # ── build ─────────────────────────────────────────────────────────────────
  build)
    case "$TARGET" in
      all)
        api_build
        ;;
      api)   api_build ;;
      *)     log_error "알 수 없는 타겟: $TARGET"; show_help; exit 1 ;;
    esac
    ;;

  # ── setup ─────────────────────────────────────────────────────────────────
  setup) setup_all ;;

  # ── help ──────────────────────────────────────────────────────────────────
  help|--help|-h|"") show_help ;;

  *) log_error "알 수 없는 명령: $CMD"; show_help; exit 1 ;;
esac
