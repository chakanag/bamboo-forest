# 대나무숲 웹 (Next.js + PixiJS)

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

## 확인

```bash
npm run typecheck
npm run lint
npm test                                  # 단위 테스트
E2E_API_URL=http://localhost:8000 npx vitest run src/lib/api.e2e.test.ts   # 켜 둔 API와 실제 연결 확인
npm run build
```

## 구조

| 위치 | 하는 일 |
| --- | --- |
| `src/lib/api.ts` | API 클라이언트. 익명 토큰을 받아 `localStorage`에 두고, 쓰기·공감·신고에 붙여 보냄. 거절된 토큰은 새로 받아 한 번 다시 시도 |
| `src/lib/stars.ts` | 별 자리(id로 고정), 크기, 밝기, 남은 수명, 별자리 선 계산 (순수 함수) |
| `src/lib/useStars.ts` | 살아 있는 별 + 영원히 남는 별을 20초마다 새로 고침 |
| `src/components/universe/scene.ts` | PixiJS 별 우주. 끌어서 둘러보기, 반짝임, 태어나고 사라지는 애니메이션 |
| `src/components/StarPanel.tsx` | 별 상세, 공감, 신고, 링크 공유 |
| `src/components/Composer.tsx` | 별 띄우기 (200자) |
| `src/app/admin/page.tsx`, `src/components/admin/AdminClient.tsx` | 관리자 화면(`/admin`): 로그인, 금칙어 추가·검색·수정·켜기/끄기·삭제, 변경 이력. 검색엔진에 노출하지 않음 |
| `src/lib/admin.ts` | 관리자 API 클라이언트. 관리자 세션 토큰만 `sessionStorage`에 두고(비밀번호는 저장 안 함), 401이면 버리고 다시 로그인 |
| `src/app/star/[id]` | 별 공유 링크. 미리보기 제목을 서버에서 채우고, 우주에서 그 별을 열어 둠 |

## 흐름

- 읽기(목록·상세)는 토큰 없이 됩니다. 상세를 열 때 토큰을 받아 두면 1인 1회 조회로 별이 밝아져요.
- 별 띄우기·공감·신고는 토큰이 필요해서, 없으면 먼저 받습니다.
- 서비스 이름과 한 줄 소개는 `src/lib/site.ts`에서 바꿉니다.
