import { describe, expect, it } from "vitest";

import {
  EMPTY_COSMOS,
  areLinked,
  galaxyBounds,
  galaxyIndex,
  galaxyLabel,
  galaxyMemberPosition,
  isSystem,
  layoutPositions,
  planetOrbits,
  starLevel,
} from "./cosmos";
import { starPosition } from "./stars";
import type { Cosmos, Star } from "./types";

function makeStar(over: Partial<Star> = {}): Star {
  return {
    id: "s1",
    content_type: "text",
    content: "별",
    created_at: "2026-12-24T00:00:00Z",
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

const cosmos: Cosmos = {
  ...EMPTY_COSMOS,
  links: [
    { a: "a", b: "b" },
    { a: "b", b: "c" },
  ],
  galaxies: [{ id: "galaxy_a", star_ids: ["a", "b", "c"] }],
};

describe("행성계", () => {
  it("이야기가 기준 수 이상이면 행성계예요", () => {
    expect(isSystem(makeStar({ planets: 2 }), 3)).toBe(false);
    expect(isSystem(makeStar({ planets: 3 }), 3)).toBe(true);
    expect(isSystem(makeStar({ planets: 9, status: "blinded" }), 3)).toBe(false);
  });

  it("이야기 수가 없는 이전 응답도 별로 봅니다", () => {
    const old = { ...makeStar(), planets: undefined } as unknown as Star;
    expect(isSystem(old, 3)).toBe(false);
  });

  it("행성 궤도는 늘 같고, 그리는 수에는 상한이 있어요", () => {
    expect(planetOrbits("s1", 3)).toEqual(planetOrbits("s1", 3));
    expect(planetOrbits("s1", 50)).toHaveLength(8);
    const radii = planetOrbits("s1", 5).map((o) => o.radius);
    expect([...radii].sort((x, y) => x - y)).toEqual(radii);
  });
});

describe("은하", () => {
  it("은하에 속한 행성계를 찾습니다", () => {
    const index = galaxyIndex(cosmos);
    expect(index.get("b")?.id).toBe("galaxy_a");
    expect(index.has("z")).toBe(false);
  });

  it("은하의 행성계는 은하 가운데에 모여요", () => {
    const stars = ["a", "b", "c", "lonely"].map((id) => makeStar({ id, planets: 3 }));
    const positions = layoutPositions(stars, cosmos);
    const { center, span } = galaxyBounds(cosmos.galaxies[0], positions);
    expect(span).toBeLessThan(0.3);
    for (const id of ["a", "b", "c"]) {
      const p = positions.get(id)!;
      expect(Math.abs(p.x - center.x)).toBeLessThan(0.2);
    }
    expect(positions.get("lonely")).toEqual(starPosition(makeStar({ id: "lonely" })));
  });

  it("은하 안의 자리는 화면 안쪽이에요", () => {
    for (let i = 0; i < 40; i++) {
      const p = galaxyMemberPosition("galaxy_x", i, 40);
      expect(p.x).toBeGreaterThanOrEqual(0.04);
      expect(p.x).toBeLessThanOrEqual(0.96);
      expect(p.y).toBeGreaterThanOrEqual(0.1);
      expect(p.y).toBeLessThanOrEqual(0.92);
    }
  });

  it("은하 이름은 이야기가 가장 많은 행성계에서 따와요", () => {
    const stars = [
      makeStar({ id: "a", content: "고양이 자랑하는 곳", planets: 5 }),
      makeStar({ id: "b", content: "강아지", planets: 3 }),
    ];
    expect(galaxyLabel(cosmos.galaxies[0], stars)).toBe("고양이 자랑하는… 은하 · 행성계 3개");
  });

  it("선과 단계를 알려 줍니다", () => {
    expect(areLinked(cosmos, "b", "a")).toBe(true);
    expect(areLinked(cosmos, "a", "c")).toBe(false);
    expect(starLevel(makeStar({ id: "a", planets: 3 }), cosmos)).toBe("galaxy");
    expect(starLevel(makeStar({ id: "x", planets: 3 }), cosmos)).toBe("system");
    expect(starLevel(makeStar({ id: "x", planets: 1 }), cosmos)).toBe("star");
  });
});
