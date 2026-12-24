#!/usr/bin/env bash
# SalStar 백업: 영원히 남는 별·금칙어·초대 코드·의견(SQLite)과 Redis(살아 있는 별)를 한 파일로
#
# 저장소 폴더에서 실행합니다 (서버에서 매일 자동으로 돌리려면 deploy/install-ops.sh).
#   bash deploy/backup.sh
#
# 만드는 파일: $BACKUP_DIR/salstar-YYYYMMDD-HHMMSS.tar.gz (+ .sha256)
#   - data/*.db      SQLite 온라인 백업 (서비스를 멈추지 않고 일관된 사본을 만듭니다)
#   - redis/dump.rdb Redis 스냅샷 (살아 있는 별, 속도 제한 키, 익명 통계)
# 보관: BACKUP_KEEP_DAYS일(기본 14일)보다 오래된 백업은 지웁니다.
#
# 설정은 환경 변수나 deploy/ops.env로 바꿉니다:
#   BACKUP_DIR=$HOME/salstar-backups  BACKUP_KEEP_DAYS=14
#   HEALTHCHECK_PING_URL=  (선택: 백업이 끝날 때마다 알리는 주소. 예: healthchecks.io 체크 주소)
#
# 백업 파일에는 별 본문과 익명 ID가 들어 있습니다. 서버 밖으로 옮겼다면 같은 보관 기간을 지켜 주세요.
set -euo pipefail

cd "$(dirname "$0")/.."
[[ -f deploy/ops.env ]] && set -a && . deploy/ops.env && set +a

BACKUP_DIR="${BACKUP_DIR:-$HOME/salstar-backups}"
BACKUP_KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
ENV_FILE="${ENV_FILE:-.env.production}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
DOCKER="${DOCKER:-docker}"
if ! $DOCKER info >/dev/null 2>&1 && [[ "$DOCKER" == "docker" ]]; then DOCKER="sudo docker"; fi
compose() { $DOCKER compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"; }

ping_status() {
  # $1: 빈 값이면 성공, /fail이면 실패
  [[ -n "${HEALTHCHECK_PING_URL:-}" ]] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null "${HEALTHCHECK_PING_URL%/}$1" || true
}
trap 'echo "백업 실패" >&2; ping_status /fail' ERR

stamp=$(date -u +%Y%m%d-%H%M%S)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/data" "$work/redis" "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

echo "== SQLite 백업"
compose exec -T api python - <<'PY'
import pathlib, sqlite3
src_dir = pathlib.Path("/app/data")
out = pathlib.Path("/tmp/salstar-backup")
out.mkdir(exist_ok=True)
for old in out.glob("*.db"):
    old.unlink()
for db in sorted(src_dir.glob("*.db")):
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(out / db.name)
    with dst:
        src.backup(dst)
    ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    src.close(); dst.close()
    if ok != "ok":
        raise SystemExit(f"{db.name} 무결성 검사 실패: {ok}")
    print(f"  {db.name} ok")
PY
compose cp api:/tmp/salstar-backup/. "$work/data/"
compose exec -T api sh -c 'rm -rf /tmp/salstar-backup'

echo "== Redis 스냅샷"
compose exec -T redis sh -c 'redis-cli --no-auth-warning --rdb /tmp/salstar-backup.rdb >/dev/null && cat /tmp/salstar-backup.rdb && rm -f /tmp/salstar-backup.rdb' \
  >"$work/redis/dump.rdb"
[[ -s "$work/redis/dump.rdb" ]] || { echo "Redis 스냅샷이 비어 있어요." >&2; false; }

archive="$BACKUP_DIR/salstar-$stamp.tar.gz"
tar -C "$work" -czf "$archive" data redis
chmod 600 "$archive"
(cd "$BACKUP_DIR" && sha256sum "$(basename "$archive")" >"$(basename "$archive").sha256")
echo "== 만든 파일: $archive ($(du -h "$archive" | cut -f1))"

echo "== ${BACKUP_KEEP_DAYS}일보다 오래된 백업 지우기"
find "$BACKUP_DIR" -maxdepth 1 -name 'salstar-*.tar.gz*' -type f -mtime "+$((BACKUP_KEEP_DAYS - 1))" -print -delete

date -u +%Y-%m-%dT%H:%M:%SZ >"$BACKUP_DIR/last-success"
ping_status ""
echo "백업 완료"
