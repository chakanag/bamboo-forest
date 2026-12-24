#!/usr/bin/env bash
# 운영 묶음 스모크 테스트: 웹, API, 익명 토큰, 별 쓰기·읽기, 실시간 연결을 한 번씩 확인합니다.
# 사용법: bash deploy/smoke-test.sh https://salstar.app
#         (로컬 Caddy 자체 인증서는 -k로 받아 줍니다)
# 운영 서버에 돌리면 시험용 별이 하나 생깁니다 (10분 뒤 사라짐).
# 클로즈드 베타(BETA_INVITE_REQUIRED=True)에서는 SMOKE_INVITE_CODE=코드 를 주면 별 쓰기까지 확인하고,
# 주지 않으면 읽기만 확인합니다. 코드 사용 횟수가 하나 올라가니 운영자용 코드를 따로 두세요.
set -euo pipefail

BASE="${1:-https://localhost}"
CURL=(curl -fsS --max-time 15)
SSE=(curl -sS -o /dev/null -w '%{http_code}' --max-time 3)
if [[ "$BASE" == *"://localhost"* ]]; then CURL+=(-k); SSE+=(-k); fi

step() { printf '• %s ... ' "$1"; }
ok() { echo "ok"; }

step "웹 첫 화면"
"${CURL[@]}" -o /dev/null "$BASE/" && ok

step "웹 매니페스트"
"${CURL[@]}" "$BASE/manifest.webmanifest" | grep -q "SalStar" && ok

step "상태 확인 (Redis·저장소)"
"${CURL[@]}" "$BASE/api/v1/health" | grep -q '"status":"ok"' && ok

step "내 별·가입 화면"
"${CURL[@]}" -o /dev/null "$BASE/me" && ok

step "약관·개인정보처리방침"
"${CURL[@]}" -o /dev/null "$BASE/terms" && "${CURL[@]}" -o /dev/null "$BASE/privacy" && ok

INVITE_REQUIRED=$("${CURL[@]}" "$BASE/api/v1/auth/beta" | python3 -c 'import sys,json; print(json.load(sys.stdin)["invite_required"])')
STAR_ID=""
if [[ "$INVITE_REQUIRED" == "True" && -z "${SMOKE_INVITE_CODE:-}" ]]; then
  echo "• 초대 코드가 필요한 베타라서 별 쓰기는 건너뜁니다 (SMOKE_INVITE_CODE를 주면 확인)"
else
  step "익명 토큰"
  BODY='{}'
  if [[ -n "${SMOKE_INVITE_CODE:-}" ]]; then
    BODY=$(python3 -c 'import json,sys; print(json.dumps({"invite_code": sys.argv[1]}))' "$SMOKE_INVITE_CODE")
  fi
  TOKEN=$("${CURL[@]}" -X POST "$BASE/api/v1/auth/anonymous" -H "Content-Type: application/json" -d "$BODY" \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')
  [[ -n "$TOKEN" ]] && ok

  step "별 쓰기"
  STAR_ID=$("${CURL[@]}" -X POST "$BASE/api/v1/posts/" \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"content":"배포 스모크 테스트 별"}' \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
  [[ -n "$STAR_ID" ]] && ok

  step "별 읽기"
  "${CURL[@]}" "$BASE/api/v1/posts/$STAR_ID" | grep -q "스모크" && ok

  step "별 목록"
  "${CURL[@]}" "$BASE/api/v1/posts/?page=1&per_page=5" | grep -q "$STAR_ID" && ok
fi

step "실시간 연결(SSE) 열림"
# 스트림은 끊기지 않으므로 3초 뒤 끊고 응답 코드만 봅니다.
code=$("${SSE[@]}" -H "Accept: text/event-stream" "$BASE/api/v1/stream" || true)
[[ "$code" == "200" ]] && ok || { echo "실패 (HTTP $code)"; exit 1; }

if [[ -n "$STAR_ID" ]]; then
  step "공유 링크 페이지"
  "${CURL[@]}" -o /dev/null "$BASE/star/$STAR_ID" && ok
fi

echo "스모크 테스트 통과: $BASE"
