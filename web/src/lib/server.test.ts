import { afterEach, describe, expect, it, vi } from "vitest";

import { headlineSize } from "./ogText";
import { fetchPermanent, lookupStar } from "./server";
import { constellationPosition, excerpt } from "./stars";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const star = {
  id: "s1",
  content_type: "text",
  content: "안녕",
  created_at: "2026-12-20T00:00:00Z",
  ttl_seconds: 300,
  expires_at: null,
  tags: [],
  views: 0,
  recommendations: 0,
  reports: 0,
  score: 0,
  brightness: 0,
  status: "active",
  planets: 0,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("서버에서 별 읽기", () => {
  it("있는 별은 found, 토큰 없이 읽는다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, star));
    vi.stubGlobal("fetch", fetchMock);
    await expect(lookupStar("s1")).resolves.toEqual({ kind: "found", star });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/posts\/s1$/);
    expect(new Headers(init?.headers).get("Authorization")).toBeNull();
  });

  it("404와 만료된 별은 사라진 별로 본다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(404, { detail: "없음" })));
    await expect(lookupStar("x")).resolves.toEqual({ kind: "gone" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(200, { ...star, status: "expired" })));
    await expect(lookupStar("x")).resolves.toEqual({ kind: "gone" });
  });

  it("API에 닿지 못하거나 500이면 모른다고 답한다 (사라졌다고 하지 않음)", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    await expect(lookupStar("x")).resolves.toEqual({ kind: "unknown" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(500, {})));
    await expect(lookupStar("x")).resolves.toEqual({ kind: "unknown" });
  });

  it("주소에 들어갈 id를 인코딩한다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(404, {}));
    vi.stubGlobal("fetch", fetchMock);
    await lookupStar("../admin?x=1");
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/posts\/\.\.%2Fadmin%3Fx%3D1$/);
  });

  it("별자리 목록을 쪽 단위로 읽고, 실패하면 null", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { posts: [], total: 0, page: 2, per_page: 60 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(fetchPermanent(2, 60)).resolves.toMatchObject({ page: 2 });
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/posts\/permanent\?page=2&per_page=60$/);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("down")));
    await expect(fetchPermanent(1, 60)).resolves.toBeNull();
  });
});

describe("미리보기 글", () => {
  it("글자 단위로 자르고 공백을 합친다", () => {
    expect(excerpt("가나다라마", 3)).toBe("가나다…");
    expect(excerpt("  줄\n바꿈   있음 ", 20)).toBe("줄 바꿈 있음");
    expect(excerpt("🌟🌟🌟", 2)).toBe("🌟🌟…");
  });

  it("긴 글일수록 글자를 줄인다", () => {
    expect(headlineSize("짧은 글")).toBe(72);
    expect(headlineSize("가".repeat(100))).toBe(42);
    expect(headlineSize("가".repeat(200))).toBe(36);
  });

  it("별자리 자리는 같은 별이면 늘 같고 화면 안에 있다", () => {
    expect(constellationPosition("a")).toEqual(constellationPosition("a"));
    for (let i = 0; i < 200; i++) {
      const p = constellationPosition(`p-${i}`);
      expect(p.x).toBeGreaterThan(0.05);
      expect(p.x).toBeLessThan(0.95);
      expect(p.y).toBeGreaterThanOrEqual(0.1);
      expect(p.y).toBeLessThanOrEqual(0.9);
    }
  });
});
