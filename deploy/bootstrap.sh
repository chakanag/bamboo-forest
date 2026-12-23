#!/usr/bin/env bash
# SalStar 서버 첫 설치 스크립트 (Amazon Linux 2023 또는 Ubuntu)
#
# 서버에 접속해서 저장소를 받은 뒤, 저장소 폴더 안에서 실행합니다.
#   bash deploy/bootstrap.sh salstar.app
#
# 하는 일
#   1. 도커와 compose 플러그인 설치 (없을 때만), buildx가 0.17보다 낮으면 업그레이드
#   2. 메모리가 2GB보다 작으면 스왑 2GB 만들기 (없을 때만)
#   3. .env.production이 없으면 만들고, 도메인과 비밀 값(토큰 키, 관리자·Redis 비밀번호)을 임의로 채우기
#   4. 도메인이 이 서버 IP를 가리키는지 확인 (아니면 HTTPS 인증서를 못 받아서 멈춤)
#   5. docker compose로 빌드하고 띄우기
#
# 다시 실행해도 됩니다. 이미 있는 .env.production은 건드리지 않습니다.
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" ]]; then
  echo "사용법: bash deploy/bootstrap.sh salstar.app" >&2
  exit 1
fi

cd "$(dirname "$0")/.."
[[ -f docker-compose.prod.yml ]] || { echo "저장소 폴더 안에서 실행해 주세요." >&2; exit 1; }

say() { printf '\n== %s\n' "$1"; }

# ── 1. 도커 ──────────────────────────────────────────────────────────────────
say "도커 확인"
if ! command -v docker >/dev/null 2>&1; then
  if command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y docker git
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo apt-get install -y docker.io git curl
  else
    echo "dnf나 apt-get이 없는 서버예요. 도커를 직접 설치해 주세요." >&2
    exit 1
  fi
fi
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER" || true

if ! sudo docker compose version >/dev/null 2>&1; then
  say "compose 플러그인 설치"
  sudo mkdir -p /usr/local/lib/docker/cli-plugins
  sudo curl -fsSL \
    "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m)" \
    -o /usr/local/lib/docker/cli-plugins/docker-compose
  sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
fi
sudo docker compose version

# 최신 compose는 빌드할 때 buildx 0.17 이상을 요구합니다.
# Amazon Linux 2023 docker 패키지의 buildx는 0.12라서 "compose build requires buildx 0.17.0 or later"로 멈춥니다.
# /usr/local/lib/docker/cli-plugins가 /usr/libexec/docker/cli-plugins보다 먼저 쓰이므로 거기에 새로 받습니다.
MIN_BUILDX="0.17.0"
buildx_ver=$(sudo docker buildx version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -z "$buildx_ver" || "$(printf '%s\n%s\n' "$MIN_BUILDX" "$buildx_ver" | sort -V | head -1)" != "$MIN_BUILDX" ]]; then
  say "buildx 업그레이드 (지금: ${buildx_ver:-없음}, 필요: ${MIN_BUILDX} 이상)"
  case "$(uname -m)" in
    x86_64) buildx_arch=amd64 ;;
    aarch64 | arm64) buildx_arch=arm64 ;;
    *) echo "buildx를 받을 수 없는 CPU 종류예요: $(uname -m)" >&2; exit 1 ;;
  esac
  buildx_tag=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/docker/buildx/releases/latest | sed 's|.*/tag/||')
  [[ "$buildx_tag" == v* ]] || { echo "buildx 최신 버전을 알아내지 못했어요." >&2; exit 1; }
  sudo mkdir -p /usr/local/lib/docker/cli-plugins
  sudo curl -fsSL \
    "https://github.com/docker/buildx/releases/download/${buildx_tag}/buildx-${buildx_tag}.linux-${buildx_arch}" \
    -o /usr/local/lib/docker/cli-plugins/docker-buildx
  sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-buildx
fi
sudo docker buildx version

# ── 2. 스왑 ──────────────────────────────────────────────────────────────────
mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
if (( mem_kb < 2000000 )) && ! sudo swapon --show | grep -q .; then
  say "메모리가 2GB보다 작아서 스왑 2GB를 만듭니다 (웹 빌드용)"
  sudo dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile swap swap defaults 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

# Redis가 백그라운드 저장을 실패하지 않도록 메모리 overcommit을 켭니다 (Redis 권장 설정).
if [[ "$(cat /proc/sys/vm/overcommit_memory)" != "1" ]]; then
  echo 'vm.overcommit_memory = 1' | sudo tee /etc/sysctl.d/99-salstar-redis.conf >/dev/null
  sudo sysctl -q -p /etc/sysctl.d/99-salstar-redis.conf
fi

# ── 3. 운영 환경 변수 ────────────────────────────────────────────────────────
rand() { python3 -c "import secrets,sys; print(secrets.token_urlsafe(int(sys.argv[1])))" "$1"; }
if [[ ! -f .env.production ]]; then
  say ".env.production 만들기"
  admin_pw=$(rand 24)
  cp deploy/env.production.example .env.production
  sed -i \
    -e "s|^SALSTAR_DOMAIN=.*|SALSTAR_DOMAIN=${DOMAIN}|" \
    -e "s|^ANON_TOKEN_SECRET=.*|ANON_TOKEN_SECRET=$(rand 48)|" \
    -e "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=${admin_pw}|" \
    -e "s|^REDIS_PASSWORD=.*|REDIS_PASSWORD=$(rand 24)|" \
    .env.production
  chmod 600 .env.production
  echo "관리자(/admin) 비밀번호: ${admin_pw}"
  echo "지금 비밀번호 관리 앱에 저장해 두세요. 나중에는 .env.production 안에서 볼 수 있습니다."
else
  echo ".env.production이 이미 있어서 그대로 씁니다."
fi

# ── 4. DNS 확인 ──────────────────────────────────────────────────────────────
say "DNS 확인: ${DOMAIN}"
server_ip=$(curl -fsS --max-time 5 https://checkip.amazonaws.com | tr -d '[:space:]' || true)
dns_ip=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1 {print $1}' || true)
echo "이 서버 공인 IP: ${server_ip:-알 수 없음} / ${DOMAIN} DNS: ${dns_ip:-없음}"
if [[ -z "$dns_ip" || "$dns_ip" != "$server_ip" ]]; then
  echo "도메인이 아직 이 서버를 가리키지 않아요. DNS A 레코드를 확인한 뒤 다시 실행해 주세요." >&2
  echo "(이대로 띄우면 HTTPS 인증서 발급이 실패를 반복합니다)" >&2
  exit 1
fi

# ── 5. 띄우기 ────────────────────────────────────────────────────────────────
say "빌드하고 띄우기 (처음에는 몇 분 걸려요)"
sudo docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build --wait --wait-timeout 300
sudo docker compose --env-file .env.production -f docker-compose.prod.yml ps

say "HTTPS 인증서 기다리기"
for _ in $(seq 1 30); do
  curl -fsS --max-time 5 -o /dev/null "https://${DOMAIN}/" && break
  sleep 4
done

say "확인"
bash deploy/smoke-test.sh "https://${DOMAIN}"
