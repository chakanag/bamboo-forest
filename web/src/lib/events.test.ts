import { describe, expect, it } from "vitest";

import { applyStarEvent, parseStarEvent } from "./events";
import type { LiveStar, Star } from "./types";

function makeStar(over: Partial<Star> = {}): Star {
  return {
    id: "s1",
    content_type: "text",
    content: "별",
    created_at: "2026-12-18T00:00:00Z",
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

const live = (over: Partial<Star> = {}, fetchedAt = 1000): LiveStar => ({
  ...makeStar(over),
  fetchedAt,
});

describe("parseStarEvent", () => {
  it("아는 이벤트만 읽는다", () => {
    expect(parseStarEvent("star.faded", '{"id":"a"}')).toEqual({
      type: "star.faded",
      data: { id: "a" },
    });
    expect(parseStarEvent("ready", "{}")).toBeNull();
    expect(parseStarEvent("star.faded", "not json")).toBeNull();
    expect(parseStarEvent("star.faded", '{"no":"id"}')).toBeNull();
    expect(parseStarEvent("star.faded", "null")).toBeNull();
  });
});

describe("applyStarEvent", () => {
  it("탄생한 별을 넣는다", () => {
    const next = applyStarEvent([], { type: "star.born", data: makeStar({ id: "new" }) }, 5000);
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ id: "new", fetchedAt: 5000 });
  });

  it("이미 있는 별이 탄생 이벤트로 오면 바꾼다 (중복 없음)", () => {
    const next = applyStarEvent(
      [live({ content: "옛" })],
      { type: "star.born", data: makeStar({ content: "새" }) },
      5000,
    );
    expect(next).toHaveLength(1);
    expect(next[0].content).toBe("새");
  });

  it("갱신은 바뀐 값만 덮고, 남은 수명이 오면 받은 시각을 맞춘다", () => {
    const stars = [live({ recommendations: 1, ttl_seconds: 100 }, 1000)];
    const next = applyStarEvent(
      stars,
      {
        type: "star.updated",
        data: { id: "s1", recommendations: 2, score: 10, brightness: 0.1, ttl_seconds: 700 },
      },
      9000,
    );
    expect(next[0]).toMatchObject({
      recommendations: 2,
      score: 10,
      ttl_seconds: 700,
      content: "별",
      fetchedAt: 9000,
    });
    expect(stars[0].recommendations).toBe(1); // 원본은 그대로
  });

  it("수명 없는 갱신(태그 등)은 받은 시각을 그대로 둔다", () => {
    const next = applyStarEvent(
      [live({}, 1000)],
      { type: "star.updated", data: { id: "s1", tags: ["일상"] } },
      9000,
    );
    expect(next[0]).toMatchObject({ tags: ["일상"], fetchedAt: 1000 });
  });

  it("모르는 별의 갱신은 무시한다", () => {
    const stars = [live()];
    expect(applyStarEvent(stars, { type: "star.updated", data: { id: "x", views: 3 } })).toBe(
      stars,
    );
  });

  it("영원히 남는 별이 되면 별 전체로 바꾼다", () => {
    const next = applyStarEvent(
      [live()],
      { type: "star.permanent", data: makeStar({ status: "permanent", brightness: 1, ttl_seconds: 0 }) },
      2000,
    );
    expect(next[0]).toMatchObject({ status: "permanent", brightness: 1 });
  });

  it("가려지거나 사라진 별은 뺀다", () => {
    const stars = [live({ id: "a" }), live({ id: "b" })];
    expect(applyStarEvent(stars, { type: "star.blinded", data: { id: "a" } }).map((s) => s.id)).toEqual(["b"]);
    expect(applyStarEvent(stars, { type: "star.faded", data: { id: "b" } }).map((s) => s.id)).toEqual(["a"]);
    expect(applyStarEvent(stars, { type: "star.faded", data: { id: "zz" } })).toBe(stars);
  });
});
