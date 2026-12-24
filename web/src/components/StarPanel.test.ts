/**
 * 별 패널: 행성계가 되어 아래에 잇기 칸이 붙어도 이야기 칸은 하나만 그려져야 합니다.
 * (이야기 칸과 잇기 칸이 같은 key를 쓰면 React가 이야기 칸을 계속 새로 붙였어요.)
 */

import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveStar, Reply } from "@/lib/types";

const replies: Reply[] = ["하나", "둘", "셋"].map((content, i) => ({
  id: `reply_${i}`,
  star_id: "post_sys",
  content,
  created_at: `2026-12-24T00:0${i}:00Z`,
  recommendations: 0,
  reports: 0,
  status: "permanent",
}));

const api = {
  ensureToken: vi.fn(async () => "t"),
  getStar: vi.fn(async () => star(3)),
  listReplies: vi.fn(async () => ({
    star_id: "post_sys",
    replies,
    total: replies.length,
    is_system: true,
    system_min_planets: 3,
  })),
  listLinks: vi.fn(async () => ({ star_id: "post_sys", is_keeper: false, links: [] })),
};

vi.mock("@/lib/api", () => ({
  ApiError: class extends Error {},
  getApi: () => api,
}));

function star(planets: number): LiveStar {
  return {
    id: "post_sys",
    content_type: "text",
    content: "행성계가 될 별",
    created_at: "2026-12-24T00:00:00Z",
    ttl_seconds: 0,
    expires_at: null,
    tags: [],
    views: 0,
    recommendations: 0,
    reports: 0,
    score: 100,
    brightness: 1,
    status: "permanent",
    planets,
    fetchedAt: Date.now(),
  };
}

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });
  }
}

describe("별 패널", () => {
  it("행성계가 되어 잇기 칸이 붙어도 이야기 칸은 하나예요", async () => {
    const { default: StarPanel } = await import("./StarPanel");
    const { default: LinksSection } = await import("./LinksSection");
    const render = (planets: number) => {
      const s = star(planets);
      // HomeClient와 같은 모양: 행성계면 잇기 칸을 children으로 넘깁니다.
      const links =
        planets >= 3
          ? createElement(LinksSection, {
              key: s.id, // 예전 HomeClient처럼 이야기 칸과 같은 key
              starId: s.id,
              planets,
              onSelect: () => {},
              onCosmosChanged: () => {},
            })
          : null;
      return createElement(
        StarPanel,
        { starId: s.id, initial: s, minPlanets: 3, onClose: () => {}, onChange: () => {} },
        links,
      );
    };

    await act(async () => root.render(render(2)));
    await flush();
    // 세 번째 이야기가 달리고, 그 뒤로 실시간 갱신이 여러 번 옵니다.
    for (let i = 0; i < 4; i++) {
      await act(async () => root.render(render(3)));
      await flush();
    }

    expect(host.querySelectorAll(".stories")).toHaveLength(1);
    expect(host.querySelectorAll(".links")).toHaveLength(1);
    expect(host.querySelectorAll(".story")).toHaveLength(3);
    // 이야기 칸이 겹치면 칸마다 이야기를 다시 불러와서 요청도 늘어났어요.
    expect(api.listReplies.mock.calls.length).toBeLessThanOrEqual(2);
  });
});
