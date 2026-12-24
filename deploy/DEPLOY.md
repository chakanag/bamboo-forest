# SalStar 운영 배포 안내

서버 한 대에 도커로 **Caddy(HTTPS) + 웹(Next.js) + API(FastAPI) + Redis**를 함께 띄우는 방법입니다.
같은 주소에서 `/api/*`는 API로, 나머지는 웹으로 보내므로 CORS 설정이 따로 필요 없습니다.

```
브라우저 ──https──▶ Caddy :443 ──┬─ /api/*  ──▶ api:8000 ──▶ redis:6379
                                └─ 나머지  ──▶ web:3000 ──(공유 미리보기)──▶ api:8000
```

| 파일 | 하는 일 |
| --- | --- |
| `Dockerfile` | API 이미지 (운영 패키지만, 루트 아닌 사용자, `/app/data` 볼륨에 SQLite) |
| `web/Dockerfile` | 웹 이미지 (Next.js standalone) |
| `docker-compose.prod.yml` | 네 컨테이너를 묶어 띄움. 바깥에는 80/443만 열림 |
| `deploy/Caddyfile` | HTTPS 인증서 자동 발급·갱신, 경로 나누기, 보안 헤더 |
| `deploy/env.production.example` | 운영 환경 변수 견본 (꼭 넣을 값 표시) |
| `deploy/compose.no-caddy.yml`, `deploy/nginx.example.conf` | 서버에 이미 nginx 등이 80/443을 쓸 때 |
| `deploy/bootstrap.sh` | 서버 첫 설치: 도커, 스왑, 비밀 값 생성, DNS 확인, 실행까지 한 번에 |
| `deploy/smoke-test.sh` | 띄운 뒤 웹·API·상태 확인·토큰·별 쓰기·실시간 연결을 한 번씩 확인 |
| `deploy/backup.sh`, `deploy/restore.sh` | SQLite·Redis 백업 파일 만들기, 그 파일로 되돌리기 |
| `deploy/watchdog.sh`, `deploy/install-ops.sh` | 서버 감시(상태·컨테이너·디스크·백업·인증서), 매일 백업·5분 감시 타이머 설치 |
| `.github/workflows/uptime.yml` | 15분마다 바깥에서 가동 확인, 실패하면 GitHub 메일 |
| `.github/workflows/ci.yml` | PR마다 API 테스트, 웹 검사·빌드, 운영 묶음 스모크 테스트 |

---

## 1. 호스팅 후보와 비용

가격은 2026년 12월 22일에 각 회사 가격 페이지에서 확인했습니다 (미국 달러, 세금 제외).

| 후보 | 구성 | 월 비용 | 장점 | 주의할 점 |
| --- | --- | --- | --- | --- |
| **A. 지금 쓰는 Lightsail 같이 쓰기** | 기존 인스턴스에 이 묶음 추가 | **추가 0달러** (도메인 별도) | 새 서버 없음, 이미 익숙함 | 다른 프로젝트와 메모리·포트를 나눠 씀. 1GB 이하면 빠듯함. 80/443을 이미 쓰면 `compose.no-caddy.yml` 방식 |
| **B. Lightsail 새 인스턴스 2GB** | 이 묶음만 따로 | **12달러** (2 vCPU, 2GB, 60GB SSD, 전송 3TB 포함) | 다른 프로젝트와 분리, 고정 IP·DNS 관리 포함 | 매달 고정 비용 |
| B-1. Lightsail 1GB | 같음 | 7달러 (1GB, 40GB, 2TB) | 더 쌈 | 서버에서 웹 이미지를 빌드하면 메모리가 모자랄 수 있음 (스왑 필요) |
| C. 관리형 서비스 나눠 쓰기 | 웹: Vercel Hobby(무료) / API: Render 512MB(7달러) / Redis: Render Key Value 256MB(10달러) | **약 17달러~** | 서버 관리 없음 | 영원히 남는 별 SQLite를 쓸 수 없어 Supabase가 필요하거나 Render 디스크(GB당 0.25달러) 필요. Vercel Hobby는 사용량을 넘으면 30일 정지될 수 있음 |

추천: **A(기존 Lightsail 재사용)로 공개 베타를 시작**하고, 사용자가 늘거나 다른 프로젝트와 부딪히면
**B(새 2GB 인스턴스)로 옮기기**. 이 저장소의 compose 묶음은 그대로 옮겨 쓸 수 있습니다.

함께 드는 비용

| 항목 | 비용 | 비고 |
| --- | --- | --- |
| 도메인 salstar.app (Route 53) | 연 20달러 | 등록·갱신 같은 값 (12월 22일 확인). 다른 등록 업체도 가능 |
| DNS | Lightsail DNS 영역: 포함 / Route 53 호스팅 영역: 월 0.50달러 | Route 53에서 사도 네임서버를 Lightsail DNS로 바꾸면 0.50달러를 아낄 수 있음 |
| HTTPS 인증서 | 0달러 | Caddy가 Let's Encrypt에서 자동 발급·갱신 |
| Lightsail 고정 IP | 0달러 | 인스턴스에 붙어 있을 때 포함 |
| AI 태그 달기 (OpenAI) | 글마다 사용량 요금 | `OPENAI_API_KEY`를 비워 두면 꺼짐 (기본) |
| 사람 확인 (Turnstile) | 0달러 | Cloudflare 계정 필요 |

출처: [Lightsail 가격](https://aws.amazon.com/lightsail/pricing/), [Route 53 가격](https://aws.amazon.com/route53/pricing/),
[Render 가격](https://render.com/pricing), [Vercel Hobby](https://vercel.com/docs/plans/hobby)

---

## 2. 도메인과 HTTPS 순서

`.app`은 브라우저가 **HTTPS로만** 여는 도메인입니다 (HSTS 사전 등록 TLD).
그래서 인증서가 붙기 전에는 주소로 들어가도 화면이 안 뜹니다. 아래 순서를 지키면 한 번에 붙습니다.

1. **호스팅 정하기** (A 또는 B). 비용이 드는 결정입니다.
2. **도메인 사기** (`salstar.app`). 비용이 드는 결정입니다.
3. **고정 IP 붙이기**: Lightsail 콘솔 → 네트워킹 → 고정 IP 만들기 → 인스턴스에 연결. (A는 이미 있으면 그대로)
4. **방화벽 열기**: 인스턴스 → 네트워킹 → IPv4 방화벽에 `TCP 80`, `TCP 443` (HTTP/3를 쓰려면 `UDP 443`도).
   80은 인증서 발급 확인용이라 꼭 열어 두세요.
5. **DNS A 레코드**: `salstar.app` → 고정 IP. (`www`도 쓰려면 `www` A 레코드 추가 후 Caddyfile의 www 블록 주석 해제)
   `dig +short salstar.app` 결과가 고정 IP로 나올 때까지 기다립니다 (보통 몇 분~1시간).
6. **서버에 띄우기** (아래 3장). Caddy가 처음 켜질 때 인증서를 받습니다.
7. **확인**: `bash deploy/smoke-test.sh https://salstar.app`
8. 필요하면 나중에: Turnstile 키 넣기, `www` 연결, 이메일 알림용 Caddy `email` 설정.

> Cloudflare 프록시(주황 구름)를 앞에 두는 경우에는 Caddy가 Cloudflare를 믿도록 `trusted_proxies` 설정을
> 추가해야 실제 사용자 IP로 속도 제한이 동작합니다. 처음에는 DNS만(회색 구름) 쓰는 것을 권합니다.

---

## 3. 서버에 띄우기 (Amazon Linux 2023 기준)

### 한 번에: 설치 스크립트

DNS A 레코드와 방화벽(80/443)을 먼저 맞춘 뒤 서버에서 실행합니다.

```bash
sudo dnf install -y git        # Ubuntu는 sudo apt-get install -y git
git clone https://github.com/chakanag/bamboo-forest.git salstar && cd salstar
bash deploy/bootstrap.sh salstar.app
```

도커·compose 설치, 스왑(메모리 2GB 미만일 때), `.env.production`과 비밀 값 생성, DNS 확인, 빌드·실행,
스모크 테스트까지 합니다. 관리자 비밀번호는 한 번 화면에 나오니 바로 저장해 두세요.

### 하나씩 직접

```bash
# 도커 설치
sudo dnf install -y docker git
sudo systemctl enable --now docker
sudo usermod -aG docker $USER   # 다시 로그인

# compose 플러그인 (AL2023 기본 저장소에는 없어서 직접 받습니다)
mkdir -p ~/.docker/cli-plugins
curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m)" \
  -o ~/.docker/cli-plugins/docker-compose
chmod +x ~/.docker/cli-plugins/docker-compose
docker compose version

# buildx 0.17 이상 (최신 compose가 빌드할 때 요구합니다. AL2023 기본 buildx는 0.12라서 새로 받습니다)
docker buildx version
# 0.17보다 낮으면 https://github.com/docker/buildx/releases 에서 최신 버전(예: v0.30.1)을 받습니다.
curl -fsSL "https://github.com/docker/buildx/releases/download/v0.30.1/buildx-v0.30.1.linux-amd64" \
  -o ~/.docker/cli-plugins/docker-buildx
chmod +x ~/.docker/cli-plugins/docker-buildx
docker buildx version

# 메모리가 1GB 이하면 빌드 중 멈추지 않게 스왑 2GB
sudo dd if=/dev/zero of=/swapfile bs=1M count=2048 && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile swap swap defaults 0 0' | sudo tee -a /etc/fstab

# 코드와 환경 변수
git clone https://github.com/chakanag/bamboo-forest.git salstar && cd salstar
cp deploy/env.production.example .env.production
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # ANON_TOKEN_SECRET 용
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # ADMIN_PASSWORD, REDIS_PASSWORD 용
vi .env.production   # SALSTAR_DOMAIN, ANON_TOKEN_SECRET, ADMIN_PASSWORD, REDIS_PASSWORD

# 띄우기
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
docker compose --env-file .env.production -f docker-compose.prod.yml ps
docker compose --env-file .env.production -f docker-compose.prod.yml logs -f caddy   # 인증서 발급 확인
```

서버에 이미 다른 사이트가 80/443을 쓰고 있다면(후보 A):

```bash
docker compose --env-file .env.production \
  -f docker-compose.prod.yml -f deploy/compose.no-caddy.yml up -d --build web api redis
# 기존 nginx에 deploy/nginx.example.conf 내용을 맞게 넣고 인증서는 기존 방식(certbot 등)으로 받기
```

### 업데이트

```bash
git pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
docker image prune -f
```

### 백업과 복구

`deploy/backup.sh`가 영원히 남는 별·금칙어·초대 코드·의견(SQLite 파일들)과 Redis(살아 있는 별,
익명 통계)를 서비스를 멈추지 않고 파일 하나(`~/salstar-backups/salstar-날짜.tar.gz`)로 만듭니다.
14일(`BACKUP_KEEP_DAYS`)보다 오래된 백업은 지웁니다.

```bash
bash deploy/backup.sh                                  # 지금 한 번
bash deploy/install-ops.sh                             # 매일 04:30(한국 시간) 자동 + 5분마다 감시 (한 번만)
ls -lh ~/salstar-backups/                              # 백업 목록
bash deploy/restore.sh ~/salstar-backups/salstar-20261224-043000.tar.gz   # 복구 ("복구"라고 입력)
```

복구는 지금 상태를 먼저 한 번 백업한 뒤 api·redis를 잠깐 멈추고 되돌립니다(수십 초). 백업한 뒤에 생긴
별·의견은 사라집니다. CI가 PR마다 백업 → 복구를 실제로 해 보고 데이터가 돌아오는지 확인합니다.

백업에는 계정(`accounts.db`)도 들어 있습니다. 복구하면 **백업한 뒤에 탈퇴한 계정과 지운 별이 되살아납니다.**
복구한 뒤에는 그사이 삭제 요청이 있었는지 확인해 다시 지워 주세요.

백업은 같은 서버 디스크에 있어서 서버가 통째로 사라지면 함께 사라집니다. 서버 밖에 두려면 아래 중에서 고르세요.

| 방법 | 비용 | 할 일 |
| --- | --- | --- |
| 가끔 내 Mac으로 받기 | 0달러 | `scp -i <키 파일>.pem ec2-user@<서버 주소>:~/salstar-backups/salstar-*.tar.gz .` |
| Lightsail 자동 스냅숏 (서버 전체, 매일) | 저장 용량 GB당 월 0.05달러 | 콘솔 → 인스턴스 → 스냅숏 → 자동 스냅숏 켜기 |

백업 파일에도 별 본문과 익명 ID가 들어 있습니다. 내 컴퓨터로 받았다면 안전한 곳에 두고,
개인정보처리방침의 "백업 보관 기간"이 지나면 지우세요.

### 모니터링 (가동 감시, 오류, 디스크)

| 무엇 | 어떻게 | 비용·계정 |
| --- | --- | --- |
| 바깥에서 가동 감시 | `.github/workflows/uptime.yml`: 15분마다 `/api/v1/health`와 첫 화면, 인증서 남은 기간 확인. 실패하면 GitHub가 메일을 보냄 | 0달러, 계정 그대로 |
| 서버 안 감시 | `deploy/watchdog.sh` (install-ops.sh가 5분마다 실행): 상태 확인, 컨테이너 healthy, 디스크 80%, 마지막 백업 26시간, 인증서 14일 | 0달러 |
| 오류 | 5xx가 나면 관리자 화면 "베타 지표"의 오류 수와 최근 오류 목록에 남음. 자세한 내용은 `docker compose ... logs api` | 0달러 |
| 알림 받을 곳 (선택) | `deploy/ops.env`의 `ALERT_WEBHOOK_URL`에 Discord·Slack 웹훅이나 ntfy 주소 | 0달러, 그 서비스 계정 필요 |

`/api/v1/health`는 Redis와 저장소가 응답하면 200, 아니면 503을 줍니다(자세한 이유는 서버 로그에만).
`/health`는 컨테이너 헬스 체크용이라 Redis 없이도 답합니다.

GitHub 예약 실행은 몇 분씩 늦을 수 있습니다. 더 빠르고 확실한 감시가 필요하면 외부 서비스를 더할 수 있어요
(새 계정이 필요해서 운영자가 정함, 2026년 12월 23일 가격 페이지 확인).

| 서비스 | 무료로 되는 것 | 유료 |
| --- | --- | --- |
| UptimeRobot | 모니터 50개, 5분 간격, Discord 등 알림 | Solo 월 9~10유로부터 (1분 간격) |
| Healthchecks.io | 체크 20개. `WATCHDOG_PING_URL`·`HEALTHCHECK_PING_URL`에 넣으면 서버가 꺼져 신호가 끊겨도 알려 줌 | 월 5달러부터 |

출처: [UptimeRobot 가격](https://uptimerobot.com/pricing/), [Healthchecks.io 가격](https://healthchecks.io/pricing),
[Lightsail 가격](https://aws.amazon.com/lightsail/pricing/)

### 서버 보안 점검 (운영자가 직접)

코드가 바꿀 수 없는 서버 설정입니다. 처음 한 번 확인해 두세요.

1. **SSH는 내 IP에서만**: Lightsail 콘솔 → 인스턴스 → 네트워킹 → IPv4 방화벽에서 SSH(22) 규칙의
   "IP 주소로 제한"을 켜고 지금 내 IP만 넣습니다. IP가 자주 바뀌면 Lightsail 브라우저 SSH를 쓰거나,
   접속할 때만 잠깐 여는 방법도 있습니다. HTTP(80)·HTTPS(443)는 모두에게 열어 둡니다.
2. **비밀번호 로그인 꺼짐 확인** (Lightsail 기본은 꺼짐, 키로만 접속):
   ```bash
   sudo sshd -T | grep -Ei '^(passwordauthentication|permitrootlogin)'
   # passwordauthentication no, permitrootlogin no 또는 without-password 이면 됩니다.
   ```
3. **보안 업데이트 자동 설치** (Amazon Linux 2023):
   ```bash
   sudo dnf install -y dnf-automatic
   sudo sed -i 's/^upgrade_type.*/upgrade_type = security/; s/^apply_updates.*/apply_updates = yes/' /etc/dnf/automatic.conf
   sudo systemctl enable --now dnf-automatic.timer
   ```
   커널 업데이트는 재부팅해야 적용됩니다. 가끔 `sudo dnf needs-restarting -r`로 확인하세요.
4. **열린 포트 확인**: `sudo ss -tlnp`에 바깥 주소(0.0.0.0)로 열린 것이 22, 80, 443뿐이어야 합니다.
   Redis(6379)와 API(8000)는 컨테이너 안에만 있어야 합니다.
5. **비밀 값 파일 권한**: `ls -l .env.production`이 `-rw-------`(600)인지 확인합니다.
   관리자 비밀번호를 바꾸려면 이 파일의 `ADMIN_PASSWORD`를 고치고 `up -d`를 다시 실행합니다(기존 관리자 세션은 모두 끝남).
6. **로그 보관**: 컨테이너 로그(접속 IP가 담긴 Caddy 접속 기록 포함)는 컨테이너마다 10MB × 5개까지만
   남고 오래된 것부터 지워집니다(`docker-compose.prod.yml`의 `logging`). 이 설정은 컨테이너를 다시
   만들 때 적용되므로, 업데이트 후 `up -d`로 다시 띄우면 됩니다.

---

## 4. 운영 환경 변수 요약

꼭 넣을 값 (비어 있으면 `docker compose`가 시작하지 않음): `SALSTAR_DOMAIN`, `ANON_TOKEN_SECRET`,
`ADMIN_PASSWORD`(12자 이상), `REDIS_PASSWORD`.

compose가 알아서 넣는 값: `DEBUG=False`, `REDIS_HOST=redis`, `TRUST_FORWARDED_FOR=True`(Caddy 뒤),
`ALLOWED_ORIGINS=https://도메인`, `TURNSTILE_ALLOWED_HOSTNAMES=도메인`, `STAR_STORE_SQLITE_PATH=/app/data/stars.db`.

비워 두면 꺼지는 기능: AI 태그 달기(`OPENAI_API_KEY`), 사람 확인(`TURNSTILE_*`), 분류 모델(`MODERATION_PROVIDER=none`).

---

## 5. 클로즈드 베타 운영

1. `.env.production`에 `BETA_INVITE_REQUIRED=True`를 넣고 `docker compose --env-file .env.production -f docker-compose.prod.yml up -d`
2. `https://도메인/admin` → 초대 코드 만들기 (메모·사용 한도) → "링크 복사"로 초대 링크(`/?invite=코드`)를 보냄
3. 코드 없이 들어온 사람은 둘러보기만 되고, 별을 띄우거나 공감할 때 코드를 물어봅니다.
4. 매일 관리자 화면에서 베타 지표·새 의견·오류를 봅니다.
5. 베타 동안은 검색엔진에 나오지 않습니다(`X-Robots-Tag: noindex`). 정식 공개 때 `.env.production`에
   `SALSTAR_ROBOTS_TAG=all`, `BETA_INVITE_REQUIRED=False`로 바꾸고 `up -d`.

스모크 테스트를 베타 중에 돌릴 때는 운영자용 코드를 하나 만들어 `SMOKE_INVITE_CODE=코드 bash deploy/smoke-test.sh https://salstar.app`
(주지 않으면 읽기만 확인합니다).

## 6. 아직 남은 것

- 이미지를 CI에서 빌드해 GHCR에 올리고 서버는 받기만 하기 (작은 서버의 빌드 부담 줄이기)
- Supabase로 옮길지 결정 (지금은 SQLite로 충분)
