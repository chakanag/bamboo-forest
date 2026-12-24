# SalStar(살별) 웹 (Next.js + PixiJS)

별 우주를 보여 주는 웹 클라이언트 뼈대입니다. API는 저장소 루트의 FastAPI를 그대로 씁니다.

## 실행

```bash
# 1) API (저장소 루트): Redis를 켜고 uvicorn 실행
docker-compose up -d
uvicorn app.main:app --reload            # http://localhost:8000

# 2) 웹
cd web
cp .env.example .env.local               # 필요하면 API 주소 수정
npm install
npm run dev                              # http://localhost:3000
```

API의 `ALLOWED_ORIGINS`에 웹 주소(`http://localhost:3000`)가 들어 있어야 브라우저가 API를 부를 수 있어요(기본값에 들어 있음).

## 관리자 화면

API 서버 `.env`에 `ADMIN_PASSWORD`(12자 이상)를 넣고 켠 뒤 `http://localhost:3000/admin`에서 그 비밀번호로 로그인합니다. 로그인할 때 적은 이름이 금칙어 변경 이력에 남아요. 비밀번호를 바꾸면 로그인해 있던 세션은 모두 끝납니다.

## 화면

| 주소 | 화면 |
| --- | --- |
| `/` | 별 우주 (목록 보기로 바꿀 수 있음). 별이 40개를 넘으면 우주가 넓어져 끌어서 둘러봐요 |
| `/constellation` | 별자리: 영원히 남은 별을 이은 그림(서버에서 SVG로 그림)과 목록, 60개씩 쪽 나눔 |
| `/star/[id]` | 별 공유 링크. 살아 있는 별은 우주에서 그 별을 열어 두고, 사라진 별은 "이 별은 사라졌어요" 안내를 보여 줌 |
| `/star/[id]/opengraph-image` | 카카오톡·X 등에 붙였을 때 보이는 미리보기 이미지(1200×630). 가려진 별은 글을 그리지 않음 |
| `/me` | 내 별: 내가 띄운 별과 쓴 이야기, 선택 가입·로그인, 계정 관리(패스키, 복구 코드, 로그아웃, 탈퇴) |
| `/offline` | 인터넷이 끊겼을 때 서비스 워커가 보여 주는 화면 |
| `/admin` | 관리자 화면 (아래) |

## 홈 화면 추가(PWA)

- `app/manifest.ts`와 `app/icon.tsx`(아이콘을 코드로 그림)로 홈 화면에 추가할 수 있어요.
- `public/sw.js`는 운영 빌드(`npm run build && npm start`)에서만 등록돼요. 화면은 늘 새로 받고, 연결이 없을 때만 `/offline`을 보여 줘요. 별 데이터(API)는 저장하지 않아요.
- 서비스 워커를 고치면 `VERSION`을 올려 주세요. 예전 저장분이 지워져요.

## 미리보기 이미지 글꼴

한글을 그리려고 `pretendard-std`(SIL OFL 1.1, 자주 쓰는 한글 2,350자)를 씁니다. 드문 글자는 빈칸으로 보일 수 있어요.

## 사람 확인 (Cloudflare Turnstile)

웹에는 따로 설정할 것이 없어요. API 서버에 `TURNSTILE_SITE_KEY`와 `TURNSTILE_SECRET_KEY`를 넣으면, 익명 토큰을 받을 때 서버가 사이트 키를 알려 주고 웹이 위젯을 띄웁니다(`src/lib/humanCheck.ts`). 위젯은 필요할 때만 보이고, 대부분은 화면 아래 작은 카드가 잠깐 떴다 사라져요. 키는 Cloudflare 대시보드의 Turnstile에서 사이트를 추가하면 받을 수 있어요.

## 확인

```bash
npm run typecheck
npm run lint
npm test                                  # 단위 테스트
E2E_API_URL=http://localhost:8000 npx vitest run src/lib/api.e2e.test.ts   # 켜 둔 API와 실제 연결 확인
E2E_API_URL=http://localhost:8000 npx vitest run src/components/account/me.e2e.test.ts   # 가입·로그인·탈퇴를 화면으로
npm run build
```

## 구조

| 위치 | 하는 일 |
| --- | --- |
| `src/lib/api.ts` | API 클라이언트. 익명 토큰을 받아 `localStorage`에 두고, 쓰기·공감·신고에 붙여 보냄. 거절된 토큰은 새로 받아 한 번 다시 시도 |
| `src/lib/passkey.ts`, `src/components/account/` | 패스키 만들기·쓰기, 내 별 화면과 가입·로그인·탈퇴 창 |
| `src/lib/stars.ts` | 별 자리(id로 고정), 크기, 밝기, 남은 수명, 별자리 선 계산 (순수 함수) |
| `src/lib/useStars.ts` | 살아 있는 별 + 영원히 남는 별을 20초마다 새로 고침 |
| `src/components/universe/scene.ts` | PixiJS 별 우주. 끌어서 둘러보기, 반짝임, 태어나는 애니메이션, 0초가 된 별이 별똥별처럼 떨어지는 애니메이션 |
| `src/components/StarPanel.tsx` | 별 상세, 공감, 신고, 링크 공유 |
| `src/components/Composer.tsx` | 별 띄우기 (200자) |
| `src/app/admin/page.tsx`, `src/components/admin/AdminClient.tsx` | 관리자 화면(`/admin`): 로그인, 금칙어 추가·검색·수정·켜기/끄기·삭제, 변경 이력. 검색엔진에 노출하지 않음 |
| `src/lib/admin.ts` | 관리자 API 클라이언트. 관리자 세션 토큰만 `sessionStorage`에 두고(비밀번호는 저장 안 함), 401이면 버리고 다시 로그인 |
| `src/app/star/[id]` | 별 공유 링크. 미리보기 제목·이미지를 서버에서 채우고, 우주에서 그 별을 열어 둠. 사라진 별은 안내 페이지 |
| `src/lib/server.ts` | 서버에서 API 읽기 (토큰 없이, 조회수에 안 들어감). 404만 "사라진 별"로, 연결 실패는 "모름"으로 구분 |
| `src/lib/og.tsx` | 미리보기 이미지 그리기 (next/og) |
| `src/lib/humanCheck.ts` | Turnstile 위젯 띄우기 |
| `src/components/ConstellationSky.tsx` | 별자리 SVG |

## 흐름

- 읽기(목록·상세)는 토큰 없이 됩니다. 상세를 열 때 토큰을 받아 두면 1인 1회 조회로 별이 밝아져요.
- 별 띄우기·공감·신고는 토큰이 필요해서, 없으면 먼저 받습니다.
- 서비스 이름과 한 줄 소개는 `src/lib/site.ts`에서 바꿉니다.
