/** 0초가 된 별을 목록에서 떠나보내는 흐름: 실시간 연결, 막판 연장, 확인 */

import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Star } from "./types";

let active: Star[] = [];
const api = {
  listActive: vi.fn(async () => ({ posts: active, total: active.length, page: 1, per_page: 100 })),
  listPermanent: vi.fn(async () => ({ posts: [] as Star[], total: 0, page: 1, per_page: 100 })),
  cosmos: vi.fn(async () => ({
    links: [],
    galaxies: [],
    system_min_planets: 3,
    galaxy_min_systems: 3,
  })),
  streamUrl: () => "/stream",
};

vi.mock("./api", () => ({ ApiError: class extends Error {}, getApi: () => api }));

class FakeSource extends EventTarget {
  static last: FakeSource;
  constructor() {
    super();
    FakeSource.last = this;
  }
  close() {}
  emit(type: string, data: unknown = {}) {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}

function star(id: string, ttl: number): Star {
  return {
    id,
    content_type: "text",
    content: id,
    created_at: "2026-12-24T00:00:00Z",
    ttl_seconds: ttl,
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
}

let root: Root;
let result: ReturnType<typeof import("./useStars").useStars>;
const ids = () => result.stars.map((s) => s.id);
const pass = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

async function start(live: boolean) {
  const { useStars } = await import("./useStars");
  const Probe = () => {
    result = useStars();
    return null;
  };
  await act(async () => root.render(createElement(Probe)));
  await pass(1);
  if (live) await act(async () => FakeSource.last.emit("ready"));
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers({ now: 1_800_000_000_000 });
  vi.stubGlobal("EventSource", FakeSource);
  vi.clearAllMocks();
  root = createRoot(document.createElement("div"));
});

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("0초가 된 별", () => {
  it("실시간 연결이 있으면 서버에 묻지 않고 바로 빠진다", async () => {
    active = [star("a", 10), star("b", 60)];
    await start(true);
    await pass(10_300);
    expect(ids()).toEqual(["a", "b"]);
    await pass(600);
    expect(ids()).toEqual(["b"]);
    expect(api.listActive).toHaveBeenCalledTimes(1);
  });

  it("막판에 공감·이야기로 수명이 늘면 빠지지 않는다", async () => {
    active = [star("a", 10)];
    await start(true);
    await pass(10_300); // 화면 시계로는 0초가 지났지만
    await act(async () => FakeSource.last.emit("star.updated", { id: "a", ttl_seconds: 60 }));
    await pass(5_000);
    expect(ids()).toEqual(["a"]);
  });

  it("실시간 연결이 없으면 먼저 확인하고, 늘어난 별은 그대로 둔다", async () => {
    active = [star("a", 10), star("b", 10)];
    await start(false);
    active = [star("b", 60)]; // a는 끝났고 b는 그사이 공감을 받음
    await pass(11_000);
    expect(api.listActive).toHaveBeenCalledTimes(2);
    expect(ids()).toEqual(["b"]);
  });

  it("확인에 실패하면 빼지 않고 다음 새로 고침을 기다린다", async () => {
    active = [star("a", 10)];
    await start(false);
    api.listActive.mockRejectedValueOnce(new Error("offline"));
    await pass(11_000);
    expect(ids()).toEqual(["a"]);
    active = [];
    await pass(10_000);
    expect(ids()).toEqual([]);
  });

  it("방금 열어 본 별도 0초가 지나면 새로 고침 뒤에 되살아나지 않는다", async () => {
    active = [star("a", 5)];
    await start(true);
    act(() => result.upsert(star("a", 5)));
    await pass(6_000);
    expect(ids()).toEqual([]);
    active = [];
    await act(async () => result.refresh());
    expect(ids()).toEqual([]);
  });

  it("줄줄이 끝나도 서버 확인은 3초에 한 번을 넘지 않는다", async () => {
    active = [1, 2, 3, 4, 5, 6].map((n) => star(`s${n}`, n));
    await start(false);
    api.listActive.mockImplementation(async () => {
      const passed = (Date.now() - 1_800_000_000_000) / 1000;
      const posts = [1, 2, 3, 4, 5, 6].filter((n) => n > passed).map((n) => star(`s${n}`, n - passed));
      return { posts, total: posts.length, page: 1, per_page: 100 };
    });
    for (let i = 0; i < 24; i++) await pass(500);
    expect(ids()).toEqual([]);
    expect(api.listActive.mock.calls.length).toBeLessThanOrEqual(5);
  });
});
