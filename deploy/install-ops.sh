#!/usr/bin/env bash
# SalStar 운영 타이머 설치 (systemd): 매일 백업 + 5분마다 서버 감시
#
# 저장소 폴더에서 한 번 실행합니다 (sudo 비밀번호를 물을 수 있어요).
#   bash deploy/install-ops.sh
#
# 설치하는 것
#   salstar-backup.timer    매일 04:30(한국 시간) deploy/backup.sh
#   salstar-watchdog.timer  5분마다 deploy/watchdog.sh
# 기록 보기: journalctl -u salstar-backup -u salstar-watchdog --since today
# 지우기:   sudo systemctl disable --now salstar-backup.timer salstar-watchdog.timer
#
# 알림 주소 등은 deploy/ops.env에 적습니다 (deploy/ops.env.example 참고, 커밋 금지).
set -euo pipefail

cd "$(dirname "$0")/.."
repo=$(pwd)
user=$(id -un)
home=$HOME

if [[ ! -f deploy/ops.env ]]; then
  cp deploy/ops.env.example deploy/ops.env
  chmod 600 deploy/ops.env
  echo "deploy/ops.env를 만들었어요. 알림을 받으려면 이 파일에 주소를 넣으세요."
fi

unit() {
  local name=$1 script=$2 desc=$3
  sudo tee "/etc/systemd/system/${name}.service" >/dev/null <<UNIT
[Unit]
Description=${desc}
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=${user}
Environment=HOME=${home}
WorkingDirectory=${repo}
ExecStart=/usr/bin/env bash ${repo}/deploy/${script}
UNIT
}

unit salstar-backup backup.sh "SalStar 백업"
unit salstar-watchdog watchdog.sh "SalStar 서버 감시"

sudo tee /etc/systemd/system/salstar-backup.timer >/dev/null <<'UNIT'
[Unit]
Description=SalStar 매일 백업

[Timer]
OnCalendar=*-*-* 04:30:00 Asia/Seoul
Persistent=true
RandomizedDelaySec=5m

[Install]
WantedBy=timers.target
UNIT

sudo tee /etc/systemd/system/salstar-watchdog.timer >/dev/null <<'UNIT'
[Unit]
Description=SalStar 5분마다 서버 감시

[Timer]
OnBootSec=3m
OnUnitActiveSec=5m

[Install]
WantedBy=timers.target
UNIT

# 서비스 사용자가 sudo 없이 도커를 쓸 수 있어야 타이머가 돕니다.
if ! id -nG "$user" | grep -qw docker; then
  sudo usermod -aG docker "$user"
  echo "${user}를 docker 그룹에 넣었어요."
fi

sudo systemctl daemon-reload
sudo systemctl enable --now salstar-backup.timer salstar-watchdog.timer
systemctl list-timers 'salstar-*' --no-pager

echo
echo "지금 한 번 백업하고 감시를 돌려 볼게요."
sudo systemctl start salstar-backup.service && echo "백업 성공: $(ls -1t "$home/salstar-backups"/salstar-*.tar.gz | head -1)"
sudo systemctl start salstar-watchdog.service || true
journalctl -u salstar-watchdog -n 3 --no-pager || true
