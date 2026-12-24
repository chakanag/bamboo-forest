#!/usr/bin/env bash
# SalStar 서버 감시: 5분마다 돌며 문제를 찾으면 로그를 남기고 (설정했으면) 알림을 보냅니다.
#
#   bash deploy/watchdog.sh          # 한 번 확인 (문제가 있으면 종료 코드 1)
#   journalctl -t salstar-watchdog   # 지난 기록 보기 (install-ops.sh로 설치했을 때)
#
# 확인하는 것
#   1. https://도메인/api/v1/health 가 200인지 (Redis·저장소 응답)
#   2. 컨테이너 네 개(caddy, web, api, redis)가 떠 있고 healthy인지
#   3. 디스크 사용률이 DISK_WARN_PERCENT(기본 80%)보다 낮은지
#   4. 마지막 백업이 BACKUP_MAX_AGE_HOURS(기본 26시간) 안인지
#   5. HTTPS 인증서가 CERT_WARN_DAYS(기본 14일)보다 많이 남았는지
#
# 알림 (deploy/ops.env, 모두 선택)
#   ALERT_WEBHOOK_URL=   문제가 생기거나 풀릴 때 글 한 줄을 POST합니다.
#                        Discord·Slack 웹훅, ntfy.sh 주소 등. 상태가 바뀔 때만 보냅니다.
#   ALERT_WEBHOOK_FORMAT=text|discord|slack  (기본 text: 본문에 글만)
#   WATCHDOG_PING_URL=   매번 결과를 알리는 주소 (예: healthchecks.io). 실패면 /fail을 붙입니다.
#                        서버가 아예 꺼져 신호가 끊겨도 그쪽에서 알려 줍니다.
set -uo pipefail

cd "$(dirname "$0")/.."
[[ -f deploy/ops.env ]] && set -a && . deploy/ops.env && set +a

ENV_FILE="${ENV_FILE:-.env.production}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
DISK_WARN_PERCENT="${DISK_WARN_PERCENT:-80}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/salstar-backups}"
BACKUP_MAX_AGE_HOURS="${BACKUP_MAX_AGE_HOURS:-26}"
CERT_WARN_DAYS="${CERT_WARN_DAYS:-14}"
STATE_FILE="${WATCHDOG_STATE_FILE:-$HOME/.salstar-watchdog-state}"
DOCKER="${DOCKER:-docker}"
if ! $DOCKER info >/dev/null 2>&1 && [[ "$DOCKER" == "docker" ]]; then DOCKER="sudo docker"; fi

domain="${SALSTAR_DOMAIN:-$(grep -E '^SALSTAR_DOMAIN=' "$ENV_FILE" 2>/dev/null | cut -d= -f2-)}"
problems=()
log() { logger -t salstar-watchdog "$1" 2>/dev/null || true; echo "$1"; }

# 1. 바깥에서 보는 상태
if [[ -n "$domain" ]]; then
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "https://${domain}/api/v1/health") || code=000
  [[ "$code" == "200" ]] || problems+=("상태 확인 실패 (HTTP $code)")
else
  problems+=("SALSTAR_DOMAIN을 알 수 없음")
fi

# 2. 컨테이너
for svc in caddy web api redis; do
  cid=$($DOCKER compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" ps -q "$svc" 2>/dev/null)
  if [[ -z "$cid" ]]; then
    problems+=("$svc 컨테이너 없음")
    continue
  fi
  state=$($DOCKER inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null)
  case "$state" in
    "running healthy" | "running none") ;;
    *) problems+=("$svc 상태: $state") ;;
  esac
done

# 3. 디스크
used=$(df -P / | awk 'NR==2 {gsub("%","",$5); print $5}')
if [[ -n "$used" ]] && (( used >= DISK_WARN_PERCENT )); then
  problems+=("디스크 ${used}% 사용 (기준 ${DISK_WARN_PERCENT}%). 'docker system df'와 'docker image prune'을 확인하세요")
fi

# 4. 백업
if [[ -f "$BACKUP_DIR/last-success" ]]; then
  last=$(date -d "$(cat "$BACKUP_DIR/last-success")" +%s 2>/dev/null || echo 0)
  age_h=$(( ($(date +%s) - last) / 3600 ))
  (( age_h <= BACKUP_MAX_AGE_HOURS )) || problems+=("마지막 백업이 ${age_h}시간 전")
else
  problems+=("백업 기록 없음 ($BACKUP_DIR/last-success)")
fi

# 5. 인증서
if [[ -n "$domain" ]]; then
  end=$(echo | timeout 10 openssl s_client -servername "$domain" -connect "${domain}:443" 2>/dev/null \
    | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [[ -n "$end" ]]; then
    days=$(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 ))
    (( days > CERT_WARN_DAYS )) || problems+=("HTTPS 인증서가 ${days}일 남음")
  else
    problems+=("HTTPS 인증서를 읽지 못함")
  fi
fi

if (( ${#problems[@]} )); then
  status="problem"
  summary="SalStar 문제 ${#problems[@]}개: $(printf '%s; ' "${problems[@]}" | sed 's/; $//')"
else
  status="ok"
  summary="SalStar 정상 (디스크 ${used:-?}%)"
fi
log "$summary"

send_alert() {
  [[ -n "${ALERT_WEBHOOK_URL:-}" ]] || return 0
  local text="$1" body
  case "${ALERT_WEBHOOK_FORMAT:-text}" in
    discord) body=$(python3 -c 'import json,sys; print(json.dumps({"content": sys.argv[1]}))' "$text")
             curl -fsS -m 10 -H 'Content-Type: application/json' -d "$body" "$ALERT_WEBHOOK_URL" -o /dev/null ;;
    slack)   body=$(python3 -c 'import json,sys; print(json.dumps({"text": sys.argv[1]}))' "$text")
             curl -fsS -m 10 -H 'Content-Type: application/json' -d "$body" "$ALERT_WEBHOOK_URL" -o /dev/null ;;
    *)       curl -fsS -m 10 --data-binary "$text" "$ALERT_WEBHOOK_URL" -o /dev/null ;;
  esac || log "알림 보내기 실패"
}

previous=$(cat "$STATE_FILE" 2>/dev/null || echo "ok")
if [[ "$status" != "$previous" ]]; then
  if [[ "$status" == "ok" ]]; then send_alert "✅ SalStar 문제가 풀렸어요"; else send_alert "⚠️ $summary"; fi
fi
echo "$status" >"$STATE_FILE"

if [[ -n "${WATCHDOG_PING_URL:-}" ]]; then
  suffix=""; [[ "$status" == "ok" ]] || suffix="/fail"
  curl -fsS -m 10 --retry 2 --data-binary "$summary" "${WATCHDOG_PING_URL%/}$suffix" -o /dev/null || true
fi

[[ "$status" == "ok" ]]
