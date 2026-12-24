import { describe, expect, it } from "vitest";

import {
  constellationEdges,
  formatRemaining,
  hashString,
  remainingSeconds,
  starAlpha,
  starPosition,
  worldScale,
  toLiveStars,
} from "./stars";
import type { LiveStar, Star } from "./types";

function makeStar(over: Partial<Star> = {}): Star {
  return {
    id: "s1",
    content_type: "text",
    content: "별",
    created_at: "2026-12-14T00:00:00Z",
    ttl_seconds: 600,
    expires_at: null,
    tags: [],
    views: 0,
    recommendations: 0,
    reports: 0,
    score: 0,
    brightness: 0,
    status: "active",
    planets: 0,
    ...over,
  };
}

describe("별 자리", () => {
  it("같은 별은 늘 같은 자리, 다른 별은 다른 자리", () => {
    expect(starPosition({ id: "a", status: "active" })).toEqual(starPosition({ id: "a", status: "active" }));
    expect(starPosition({ id: "a", status: "active" })).not.toEqual(
      starPosition({ id: "b", status: "active" }),
    );
    expect(hashString("a")).not.toBe(hashString("b"));
  });

  it("자리는 우주 안(0~1)에 있고 영원히 남는 별은 가운데 띠에 모인다", () => {
    for (let i = 0; i < 200; i++) {
      const p = starPosition({ id: `id-${i}`, status: "active" });
      expect(p.x).toBeGreaterThan(0);
      expect(p.x).toBeLessThan(1);
      const q = starPosition({ id: `id-${i}`, status: "permanent" });
      expect(q.y).toBeGreaterThanOrEqual(0.35);
      expect(q.y).toBeLessThanOrEqual(0.65);
    }
  });
});

describe("수명", () => {
  it("받은 뒤 흐른 시간만큼 남은 수명이 줄고 0 아래로는 안 간다", () => {
    const s: LiveStar = { ...makeStar({ ttl_seconds: 100 }), fetchedAt: 1_000_000 };
    expect(remainingSeconds(s, 1_000_000 + 40_000)).toBe(60);
    expect(remainingSeconds(s, 1_000_000 + 500_000)).toBe(0);
    expect(remainingSeconds({ ...s, status: "permanent" }, 9e12)).toBe(Infinity);
  });

  it("사라질 때가 가까울수록 흐려진다", () => {
    const s: LiveStar = { ...makeStar({ ttl_seconds: 600 }), fetchedAt: 0 };
    expect(starAlpha(s, 0)).toBe(1);
    expect(starAlpha(s, 570_000)).toBeLessThan(0.5);
  });

  it("남은 시간을 한국어로 보여 준다", () => {
    expect(formatRemaining(552)).toBe("9분 12초");
    expect(formatRemaining(7380)).toBe("2시간 3분");
    expect(formatRemaining(3)).toBe("곧 사라져요");
    expect(formatRemaining(0)).toBe("사라졌어요");
    expect(formatRemaining(Infinity)).toBe("영원히 남아요");
  });
});

describe("목록 합치기와 별자리", () => {
  it("같은 id는 하나만 남기고 만료된 별은 뺀다", () => {
    const live = toLiveStars(
      [[makeStar({ id: "a", status: "permanent" })], [makeStar({ id: "a" }), makeStar({ id: "b", status: "expired" })]],
      5,
    );
    expect(live).toHaveLength(1);
    expect(live[0].fetchedAt).toBe(5);
  });

  it("별자리 선은 겹치지 않게 가장 가까운 별끼리 잇는다", () => {
    const edges = constellationEdges([
      { id: "a", x: 0, y: 0 },
      { id: "b", x: 1, y: 0 },
      { id: "c", x: 10, y: 0 },
    ]);
    expect(edges).toEqual([
      ["a", "b"],
      ["b", "c"],
    ]);
    expect(constellationEdges([{ id: "solo", x: 0, y: 0 }])).toEqual([]);
  });
});

describe("우주 넓이", () => {
  it("별이 적으면 화면 하나, 많아지면 단계로 넓어진다", () => {
    expect(worldScale(0)).toBe(1);
    expect(worldScale(40)).toBe(1);
    expect(worldScale(41)).toBe(1.5);
    expect(worldScale(200)).toBe(2);
    expect(worldScale(5000)).toBe(2.5);
  });

  it("떠 있는 별은 제목줄·상태줄 자리를 비운다", () => {
    for (let i = 0; i < 300; i++) {
      const p = starPosition({ id: `s-${i}`, status: "active" });
      expect(p.y).toBeGreaterThanOrEqual(0.12);
      expect(p.y).toBeLessThanOrEqual(0.9);
    }
  });
});
