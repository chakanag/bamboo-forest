#!/usr/bin/env bash
# 운영 묶음 스모크 테스트: 웹, API, 익명 토큰, 별 쓰기·읽기, 실시간 연결을 한 번씩 확인합니다.
# 사용법: bash deploy/smoke-test.sh https://salstar.app
#         (로컬 Caddy 자체 인증서는 -k로 받아 줍니다)
# 운영 서버에 돌리면 시험용 별이 하나 생깁니다 (10분 뒤 사라짐).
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

step "익명 토큰"
TOKEN=$("${CURL[@]}" -X POST "$BASE/api/v1/auth/anonymous" \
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

step "실시간 연결(SSE) 열림"
# 스트림은 끊기지 않으므로 3초 뒤 끊고 응답 코드만 봅니다.
code=$("${SSE[@]}" -H "Accept: text/event-stream" "$BASE/api/v1/stream" || true)
[[ "$code" == "200" ]] && ok || { echo "실패 (HTTP $code)"; exit 1; }

step "공유 링크 페이지"
"${CURL[@]}" -o /dev/null "$BASE/star/$STAR_ID" && ok

echo "스모크 테스트 통과: $BASE"
