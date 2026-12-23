# ☄️ SalStar 살별 (Project: Time-Limited)

> **"모든 감정에는 유효기간이 있다."**
>
> 관심받은 별은 영원히 남고, 잊힌 별은 사라지는 익명 SNS **SalStar(살별)**. 살별은 혜성을 뜻하는 우리말입니다.
>
> 시간 제한이 있는 익명 서비스. 사용자의 공감(추천)을 통해 글의 수명을 연장하고, AI를 통해 시대의 의제를 파악하는 소셜 플랫폼 프로젝트입니다.

## 1. 프로젝트 개요 (Overview)
이 서비스는 휘발성(Volatility)과 공감(Empathy)을 결합한 익명 커뮤니티입니다. 기본적으로 모든 글은 10분 뒤 사라지지만, 타인의 공감을 얻으면 생명력을 얻어 더 오래 세상에 머물 수 있습니다.

### 핵심 가치
* **Simple:** 200자 내외의 짧은 글, 직관적인 UI.
* **Ephemeral:** 기본 10분 노출 후 자동 삭제 (Redis TTL 활용).
* **Survival:** 추천을 통한 시간 연장 게임화(Gamification).
* **Analytics:** AI를 활용한 카테고리 자동화 및 시대적 의제(Agenda) 분석.

---

## 2. 핵심 기능 및 규칙 (Business Logic)

### 📝 작성 (Write)
* **제약:** 200글자 내외의 텍스트만 작성 가능.
* **AI 태깅:** 작성 시 AI가 내용을 분석하여 자동으로 카테고리/태그 부여.

### ⏳ 생명주기 (Lifecycle - 밝기 점수)
1. **기본 수명:** 별이 생기면 **10분(600초)** 카운트다운 시작.
2. **밝기 점수:** 1인 1회 조회 **+1점**, 1인 1회 공감 **+5점**. 점수 1점마다 남은 수명이 **60초** 늘어납니다(남은 수명 상한 24시간).
3. **영원히 남는 별:** 점수가 **100점**에 닿으면 시간 제한이 풀리고 영구 저장소(별자리)로 옮겨집니다. 영원히 남는 별도 계속 공감·신고를 받습니다.
4. **소멸:** 시간이 0이 되면 사라집니다.
5. 모든 수치는 `.env`의 `STAR_*` 설정으로 바꿀 수 있습니다.

### 🛡️ 관리 및 제재 (Moderation)
* **익명 토큰:** 가입 없이 기기마다 익명 토큰을 받습니다. 작성·공감·신고에 필요하고, 조회·공감·신고는 익명 ID당 한 번만 셉니다.
* **신고:** 서로 다른 사람의 신고가 **50회**에 닿으면 **비노출(Blind)** 처리.
* **사람 확인(선택):** `TURNSTILE_SITE_KEY`와 `TURNSTILE_SECRET_KEY`를 넣으면 익명 토큰을 받을 때 Cloudflare Turnstile 확인을 거칩니다(기본 꺼짐). 확인 토큰 없이 부르면 403과 `detail.code=HUMAN_CHECK_REQUIRED`, `detail.site_key`가 와서 웹이 위젯을 띄운 뒤 `{"turnstile_token": ...}`으로 다시 요청합니다. 익명 토큰이 1인 1회 공감·신고·작성의 단위라 발급 한 곳만 막으면 됩니다.
* **속도 제한:** 토큰 발급(IP당), 작성(익명 ID·IP당), 공감·신고(익명 ID당), 실시간 연결(IP당) 횟수를 제한합니다.
* **글 검사:** 작성 시 전화번호·주민등록번호·이메일 같은 개인정보와 금칙어를 막습니다. 거절되면 400과 `detail.code=CONTENT_REJECTED`, `detail.reason`이 옵니다. 자해·자살을 암시하는 글은 막지 않고, 응답의 `support`로 자살예방상담전화 109 안내를 함께 돌려줍니다.
* **금칙어 관리:** 운영자가 웹 `/admin`에서 금칙어를 추가·수정·켜기/끄기·삭제하고 변경 이력을 봅니다. 서버에 `ADMIN_PASSWORD`(12자 이상)를 넣어야 켜집니다. 금칙어는 영구 저장소(SQLite 또는 Supabase, `supabase/migrations/0002_blocked_words.sql`)에 있고, 바꾸면 다음 글부터 바로 적용됩니다. API는 `/api/v1/admin/*`입니다.
* **분류 모델(선택):** `MODERATION_PROVIDER=http`로 직접 띄운 분류 서버(로컬 LLM, 경량 모델)를 붙일 수 있습니다(기본 꺼짐, 외부 유료 API 없음). 계약은 `app/services/moderation_providers.py`에 있습니다.

### 🔌 API 요약 (v1)
| 메서드 | 경로 | 토큰 | 설명 |
|---|---|---|---|
| POST | `/api/v1/auth/anonymous` | - | 익명 토큰 발급(사람 확인이 켜져 있으면 본문에 `turnstile_token`). 이후 `Authorization: Bearer <token>` |
| POST | `/api/v1/posts/` | 필요 | 별 만들기 (`content`, `content_type`=`text`) |
| GET | `/api/v1/posts/` | - | 살아 있는 별 목록 |
| GET | `/api/v1/posts/permanent` | - | 영원히 남는 별 목록 (별자리) |
| GET | `/api/v1/posts/{id}` | 선택 | 상세. 토큰이 있으면 1인 1회 조회로 셈 |
| POST | `/api/v1/posts/{id}/recommend` | 필요 | 공감 (1인 1회) |
| POST | `/api/v1/posts/{id}/report` | 필요 | 신고 (1인 1회) |
| GET | `/api/v1/posts/ranking/{views\|recs}` | - | 살아 있는 별 랭킹 |
| GET | `/api/v1/stream` | - | 실시간 이벤트(SSE): `star.born`, `star.updated`, `star.permanent`, `star.blinded`, `star.faded`, `resync` |
| POST | `/api/v1/admin/session` | - | 관리자 로그인 (`password`, `name`). 관리자 세션 토큰 발급 |
| GET·POST | `/api/v1/admin/blocked-words` | 관리자 | 금칙어 목록(`q`, `active`)·추가 |
| PATCH·DELETE | `/api/v1/admin/blocked-words/{id}` | 관리자 | 금칙어 수정·켜기/끄기·삭제 |
| GET | `/api/v1/admin/blocked-words/history` | 관리자 | 금칙어 변경 이력 |

응답에는 서버가 계산한 `ttl_seconds`, `expires_at`, `score`, `brightness`(0~1)가 들어 있어 클라이언트는 보여주기만 하면 됩니다.

### 📜 API 계약
웹·iOS·Android가 함께 쓰는 계약은 `contracts/openapi.json`입니다. API를 바꾸면 `tests/test_openapi_contract.py`가 실패하고, 호환이 깨지는 변경(엔드포인트·필드 삭제, 타입 변경, 새 필수 값)을 알려줍니다. 의도한 변경이면 계약을 갱신해 함께 커밋합니다.
```bash
python scripts/openapi_contract.py          # 계약과 비교
python scripts/openapi_contract.py --write  # 계약 갱신
```

### 💾 영구 저장소
* 기본은 로컬 SQLite 파일(`data/stars.db`)이라 외부 서비스 없이 돌아갑니다.
* Supabase를 쓰려면 `supabase/migrations/0001_permanent_stars.sql`을 실행하고 `.env`에 `STAR_STORE_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`를 넣습니다.

---

## 3. 기술 스택 (Tech Stack)

효율적인 1인 개발과 고성능 처리를 위해 다음 스택을 사용합니다.

| 구분 | 기술 | 설명 |
| :--- | :--- | :--- |
| **Backend** | **Python FastAPI** | 비동기 처리 지원, 높은 생산성, AI 라이브러리 연동 용이 |
| **Database** | **Redis** | 게시글의 수명(TTL) 관리, 실시간 랭킹/조회수 처리 (Hot Data) |
| **Database** | **Supabase (PostgreSQL)** | 영구 데이터 저장, 사용자 인증(Auth), 벡터 검색 (Cold Data) |
| **Frontend** | **Web (Next.js + PixiJS, `web/`)** | 별 우주, 별자리, 공유 링크와 미리보기 이미지, PWA. iOS·Android는 웹 지표를 본 뒤 네이티브로 따로 개발. 기존 Flutter 앱은 `archive/flutter-app` 태그에 보관 |
| **AI/ML** | **OpenAI API** | 글 카테고리 분류, 요약, 감정 분석 |
| **Infra** | **Docker** | 개발 환경의 일관성 유지 (Redis 등) |

---

## 4. 시스템 아키텍처 (Architecture)

```mermaid
graph TD
    User[User Client (Web)] -->|API Request| API[FastAPI Gateway]
    
    subgraph "Backend Logic"
        API -->|1. Write/Read (TTL)| Redis[(Redis Cache)]
        API -->|2. Archive/Log| DB[(Supabase PG)]
        API -->|3. Analyze| AI[AI Agent]
    end
    
    Redis -->|Expired| DB
    AI -->|Tagging/Summary| DB
```
---

## 5. 프로젝트 구조(directory Structure)
```
bamboo-forest/
├── app/
│   ├── main.py          # App Entry Point
│   ├── api/             # Endpoints (v1)
│   ├── core/            # Config, Security
│   ├── models/          # DB Models
│   ├── schemas/         # Pydantic DTOs
│   └── services/        # Business Logic (Redis, AI)
├── docker-compose.yml   # Redis & Local Infra
├── requirements.txt     # Python Dependencies (운영)
├── requirements-dev.txt # 테스트·린트 도구 포함
└── .env                 # Environment Variables
```

---

## 6. 시작하기 (Getting Started)

### **사전 준비**
* Python 3.10+

* Docker & Docker Compose

### 설치 및 실행
1. **환경 설정 및 패키지 설치**
``` 
Bash

python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
```

2. **인프라 실행 (Redis)**
```
Bash

docker-compose up -d
```
3. **서버 실행**
```
Bash

uvicorn app.main:app --reload
```
* Swagger API Docs: http://localhost:8000/docs

## 6-1. 운영 배포 (Deploy)

서버 한 대에 도커로 Caddy(HTTPS 자동) + 웹 + API + Redis를 띄웁니다.

```bash
cp deploy/env.production.example .env.production   # 꼭 넣을 값: 도메인, 토큰 키, 관리자·Redis 비밀번호
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
bash deploy/smoke-test.sh https://도메인
```

호스팅 후보별 비용, 도메인·HTTPS 연결 순서, 기존 nginx 서버에 붙이는 방법은 [deploy/DEPLOY.md](deploy/DEPLOY.md)를 보세요.
PR마다 GitHub Actions(`.github/workflows/ci.yml`)가 API 테스트, 웹 검사·빌드, 운영 묶음 스모크 테스트를 돌립니다.

## 7. 개발 로드맵 (Roadmap)
[ ] Phase 1: MVP (Core Logic)

[x] 프로젝트 세팅 및 Redis 연동

[ ] 게시글 작성 API (TTL 10분 설정)

[ ] 게시글 조회 및 추천(시간 연장) 로직 구현

[ ] Phase 2: Client & AI

[ ] 웹 기본 UI (타임라인) 구현 (Flutter 앱은 `archive/flutter-app` 태그에 보관)

[ ] OpenAI API 연동 (자동 태깅)

[ ] Phase 3: Stabilization & Analytics

[ ] Supabase 영구 저장소 연동 (명예의 전당)

[ ] 신고 처리 및 관리자 기능

[ ] 통계 대시보드 API

---

### ✅ Next Step
`README.md` 파일을 저장하신 후, OpenCode 채팅창에 아래와 같이 입력하여 **본격적인 개발(Phase 1)**을 시작해보세요.

> **"README.md 파일 내용을 참고해서, `app/api/endpoints/posts.py`에 게시글 작성(POST) 및 조회(GET) API를 만들어줘. Redis를 사용해서 10분 뒤에 삭제되는 로직이 포함되어야 해."**