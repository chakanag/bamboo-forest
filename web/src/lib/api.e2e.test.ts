/**
 * 실제 API와 붙여 보는 확인 (평소 `npm test`에서는 건너뜁니다)
 *
 *   E2E_API_URL=http://localhost:8000 npx vitest run src/lib/api.e2e.test.ts
 *
 * API가 Redis와 함께 켜져 있어야 합니다. 테스트용 별을 하나 만듭니다.
 */
import { describe, expect, it } from "vitest";

import { ApiError, createApiClient } from "./api";

const base = process.env.E2E_API_URL;

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  };
}

describe.skipIf(!base)("실제 API 연결", () => {
  it("토큰 받기 → 별 띄우기 → 목록·상세 → 공감(1인 1회) → 신고", async () => {
    const me = createApiClient({ baseUrl: base!, storage: memoryStorage() });
    const other = createApiClient({ baseUrl: base!, storage: memoryStorage() });

    const created = await me.createStar(`웹 연결 확인 ${Date.now()}`);
    expect(created.status).toBe("active");
    expect(me.hasToken()).toBe(true);

    const list = await other.listActive();
    expect(list.posts.some((p) => p.id === created.id)).toBe(true);

    await other.ensureToken();
    const viewed = await other.getStar(created.id);
    expect(viewed.views).toBe(1);
    const again = await other.getStar(created.id);
    expect(again.views).toBe(1); // 같은 사람은 한 번만 셉니다

    const rec = await other.recommend(created.id);
    expect(rec.success).toBe(true);
    expect(rec.score).toBeGreaterThan(viewed.score);
    const dup = await other.recommend(created.id);
    expect(dup.already_recommended).toBe(true);

    const rep = await other.report(created.id);
    expect(rep.reports).toBe(1);

    const permanent = await me.listPermanent();
    expect(Array.isArray(permanent.posts)).toBe(true);

    const missing = await me.getStar("no-such-star").catch((e) => e);
    expect(missing).toBeInstanceOf(ApiError);
    expect(missing.status).toBe(404);
  });

  it("잘못 저장된 토큰은 새로 받아 다시 시도한다", async () => {
    const storage = memoryStorage();
    storage.setItem("bamboo-forest.anon-token", "broken.token");
    const api = createApiClient({ baseUrl: base!, storage });
    const created = await api.createStar(`토큰 재발급 확인 ${Date.now()}`);
    expect(created.id).toBeTruthy();
    expect(storage.getItem("bamboo-forest.anon-token")).not.toBe("broken.token");
  });
});
