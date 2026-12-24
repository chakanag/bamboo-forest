import { describe, expect, it } from "vitest";

import {
  FAREWELL_GRACE_MS,
  JUST_EXPIRED_MS,
  fallAngle,
  fallFrame,
  farewellOf,
  nextDueIn,
  settleStars,
} from "./farewell";
import type { LiveStar } from "./types";

function star(over: Partial<LiveStar> = {}): LiveStar {
  return {
    id: "s1",
    content_type: "text",
    content: "별",
    created_at: "2026-12-24T00:00:00Z",
    ttl_seconds: 10,
    expires_at: null,
    tags: [],
    views: 0,
    recommendations: 0,
    reports: 0,
    score: 0,
    brightness: 0,
    status: "active",
    planets: 0,
    fetchedAt: 0,
    ...over,
  };
}

const ZERO = 10_000; // star()의 수명이 0초가 되는 시각
const DUE = ZERO + FAREWELL_GRACE_MS;

describe("떠나는 모습", () => {
  it("0초가 된 별은 떨어지고, 시간이 남았는데 빠진 별은 흐려진다", () => {
    expect(farewellOf(star(), ZERO)).toBe("fall");
    expect(farewellOf(star({ ttl_seconds: 300 }), ZERO)).toBe("fade"); // 관리자 삭제, 가려짐, 탈퇴
  });

  it("한참 전에 끝난 별은 떨어지지 않는다 (다른 탭을 보다 돌아왔을 때)", () => {
    expect(farewellOf(star(), ZERO + JUST_EXPIRED_MS + 1)).toBe("fade");
  });

  it("영원히 남는 별, 가려진 별, 움직임 줄이기에서는 떨어지지 않는다", () => {
    expect(farewellOf(star({ status: "permanent" }), ZERO)).toBe("fade");
    expect(farewellOf(star({ status: "blinded" }), ZERO)).toBe("fade");
    expect(farewellOf(star(), ZERO, true)).toBe("fade");
  });
});

describe("언제 떠나보낼지", () => {
  it("가장 먼저 끝나는 별에 맞추고, 영원히 남는 별만 있으면 기다리지 않는다", () => {
    const stars = [star({ id: "a", ttl_seconds: 60 }), star({ id: "b" })];
    expect(nextDueIn(stars, 0)).toBe(DUE);
    expect(nextDueIn([star({ status: "permanent" })], 0)).toBeNull();
    expect(nextDueIn([], 0)).toBeNull();
  });

  it("실시간 연결이 있으면 기다린 뒤 바로 뺀다", () => {
    const stars = [star(), star({ id: "b", ttl_seconds: 60 })];
    expect(settleStars(stars, true, DUE - 1)).toEqual({ stars, confirm: false });
    const settled = settleStars(stars, true, DUE);
    expect(settled.stars.map((s) => s.id)).toEqual(["b"]);
    expect(settled.confirm).toBe(false);
  });

  it("연결이 없거나 0초를 한참 지났으면 빼지 않고 서버에 확인한다", () => {
    const stars = [star()];
    expect(settleStars(stars, false, DUE)).toEqual({ stars, confirm: true });
    expect(settleStars(stars, true, ZERO + JUST_EXPIRED_MS + 1)).toEqual({ stars, confirm: true });
  });
});

describe("떨어지는 움직임", () => {
  it("행성을 모으며 밝아진 다음, 아래로 떨어지며 사라진다", () => {
    const first = fallFrame(0, 0.2);
    expect(first).toMatchObject({ travel: 0, tail: 0, alpha: 0.2, orbit: 1 });
    const bright = fallFrame(0.3, 0.2);
    expect(bright.alpha).toBe(1);
    expect(bright.orbit).toBe(0);
    let last = 0;
    for (let k = 0.3; k <= 1; k += 0.05) {
      const f = fallFrame(k, 0.2);
      expect(f.travel).toBeGreaterThanOrEqual(last);
      expect(f.tail).toBeLessThanOrEqual(f.travel); // 꼬리가 출발한 자리보다 뒤로 나가지 않음
      last = f.travel;
    }
    expect(fallFrame(0.65, 0.2).tail).toBeGreaterThan(0.1);
    expect(fallFrame(1, 0.2).alpha).toBeCloseTo(0);
  });

  it("늘 아래쪽, 화면 가운데 쪽으로 떨어진다", () => {
    for (let i = 0; i < 100; i++) {
      const left = fallAngle(`s-${i}`, 0.2);
      const right = fallAngle(`s-${i}`, 0.8);
      expect(Math.sin(left)).toBeGreaterThan(0);
      expect(Math.cos(left)).toBeGreaterThan(0);
      expect(Math.sin(right)).toBeGreaterThan(0);
      expect(Math.cos(right)).toBeLessThan(0);
    }
  });
});
