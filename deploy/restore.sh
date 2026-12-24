#!/usr/bin/env bash
# SalStar 복구: deploy/backup.sh가 만든 파일로 SQLite와 Redis를 되돌립니다.
#
#   bash deploy/restore.sh ~/salstar-backups/salstar-20261224-043000.tar.gz
#
# 하는 일
#   1. 체크섬(.sha256)이 있으면 확인
#   2. 지금 상태를 먼저 한 번 백업 (되돌리기용, BACKUP_DIR에 남음)
#   3. api와 redis를 멈추고, 볼륨의 SQLite 파일과 Redis 데이터를 백업 내용으로 바꿈
#   4. 다시 띄우고 상태 확인
#
# 백업한 뒤에 생긴 별·의견은 사라집니다. "복구"라고 입력해야 진행합니다 (YES=1이면 묻지 않음).
set -euo pipefail

archive="${1:-}"
[[ -f "$archive" ]] || { echo "사용법: bash deploy/restore.sh <백업 파일.tar.gz>" >&2; exit 1; }
archive=$(cd "$(dirname "$archive")" && pwd)/$(basename "$archive")

cd "$(dirname "$0")/.."
[[ -f deploy/ops.env ]] && set -a && . deploy/ops.env && set +a
ENV_FILE="${ENV_FILE:-.env.production}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
DOCKER="${DOCKER:-docker}"
if ! $DOCKER info >/dev/null 2>&1 && [[ "$DOCKER" == "docker" ]]; then DOCKER="sudo docker"; fi
compose() { $DOCKER compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"; }

if [[ -f "$archive.sha256" ]]; then
  echo "== 체크섬 확인"
  (cd "$(dirname "$archive")" && sha256sum -c "$(basename "$archive").sha256")
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf "$archive"
[[ -d "$work/data" && -f "$work/redis/dump.rdb" ]] || { echo "SalStar 백업 파일이 아니에요." >&2; exit 1; }
echo "백업 안의 파일:"
(cd "$work" && find data redis -type f -exec ls -l {} \;)

if [[ "${YES:-}" != "1" ]]; then
  read -r -p "백업한 뒤에 생긴 별·의견은 사라져요. 계속하려면 '복구'라고 입력하세요: " answer
  [[ "$answer" == "복구" ]] || { echo "취소했어요."; exit 1; }
fi

echo "== 지금 상태를 먼저 백업 (되돌리기용)"
bash deploy/backup.sh || echo "지금 상태 백업에 실패했어요 (계속합니다)." >&2

echo "== api, redis 멈추기"
compose stop api redis

echo "== SQLite 되돌리기"
compose run --rm --no-deps -T --entrypoint sh -v "$work/data:/restore:ro" api -c \
  'set -e; rm -f /app/data/*.db-wal /app/data/*.db-shm; cp /restore/*.db /app/data/; ls -l /app/data'

echo "== Redis 되돌리기"
# appendonly(AOF)가 켜져 있으면 Redis는 AOF만 읽고 dump.rdb는 무시합니다.
# 그래서 기존 AOF는 옆으로 옮기고, 임시 Redis를 AOF 없이 띄워 dump.rdb를 읽힌 다음
# AOF를 켜서 지금 내용으로 새 AOF를 만들고 끕니다. 그다음 평소 설정으로 띄우면 됩니다.
compose run --rm --no-deps -T --entrypoint sh -v "$work/redis:/restore:ro" redis -c '
set -e
ts=$(date +%s)
[ -d /data/appendonlydir ] && mv /data/appendonlydir /data/appendonlydir.before-restore-$ts
cp /restore/dump.rdb /data/dump.rdb
redis-server --port 6391 --dir /data --appendonly no --save "" --daemonize yes
for i in $(seq 1 60); do
  redis-cli -p 6391 info persistence 2>/dev/null | grep -q "loading:0" && break
  sleep 1
done
redis-cli -p 6391 config set appendonly yes >/dev/null
for i in $(seq 1 120); do
  info=$(redis-cli -p 6391 info persistence)
  if echo "$info" | grep -q "aof_rewrite_in_progress:0" && echo "$info" | grep -q "aof_rewrite_scheduled:0" \
     && [ -f /data/appendonlydir/appendonly.aof.manifest ]; then break; fi
  sleep 1
done
echo "되돌린 키 수: $(redis-cli -p 6391 dbsize)"
redis-cli -p 6391 shutdown
chown -R redis:redis /data 2>/dev/null || true
ls -l /data'

echo "== 다시 띄우기"
compose up -d --wait --wait-timeout 180 redis api
compose ps
echo "복구 완료. 확인: bash deploy/smoke-test.sh https://\$SALSTAR_DOMAIN"
echo "문제가 없으면 Redis 볼륨의 appendonlydir.before-restore-* 폴더는 지워도 됩니다."
