/**
 * 실시간 별 이벤트 (서버의 GET /api/v1/stream, app/services/events.py와 맞춥니다)
 *
 * 받은 이벤트를 화면의 별 목록에 반영하는 순수 함수들입니다.
 */

import type { LiveStar, Star } from "./types";

export const STAR_EVENT_TYPES = [
  "star.born",
  "star.updated",
  "star.permanent",
  "star.blinded",
  "star.faded",
] as const;

export type StarEventType = (typeof STAR_EVENT_TYPES)[number];

export type StarEvent =
  | { type: "star.born" | "star.permanent"; data: Star }
  | { type: "star.updated"; data: Partial<Star> & { id: string } }
  | { type: "star.blinded" | "star.faded"; data: { id: string } };

/** SSE 메시지 하나를 이벤트로 읽습니다. 모양이 맞지 않으면 null. */
export function parseStarEvent(type: string, raw: string): StarEvent | null {
  if (!(STAR_EVENT_TYPES as readonly string[]).includes(type)) return null;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || typeof (data as { id?: unknown }).id !== "string") {
    return null;
  }
  return { type, data } as StarEvent;
}

/**
 * 이벤트를 별 목록에 반영한 새 목록을 돌려줍니다. 바뀐 게 없으면 같은 배열을 돌려줍니다.
 *
 * - 탄생·영구 승격: 별 전체로 넣거나 바꿉니다.
 * - 갱신: 이미 있는 별에만 바뀐 값을 덮습니다. 남은 수명이 오면 받은 시각을 지금으로 맞춥니다.
 * - 블라인드·소멸: 목록에서 뺍니다.
 */
export function applyStarEvent(stars: LiveStar[], event: StarEvent, now = Date.now()): LiveStar[] {
  const id = event.data.id;
  const index = stars.findIndex((s) => s.id === id);

  switch (event.type) {
    case "star.born":
    case "star.permanent": {
      const live: LiveStar = { ...event.data, fetchedAt: now };
      if (index === -1) return [...stars, live];
      const next = stars.slice();
      next[index] = live;
      return next;
    }
    case "star.updated": {
      if (index === -1) return stars;
      const current = stars[index];
      const patch = event.data;
      const updated: LiveStar = {
        ...current,
        ...patch,
        fetchedAt: patch.ttl_seconds !== undefined ? now : current.fetchedAt,
      };
      const next = stars.slice();
      next[index] = updated;
      return next;
    }
    case "star.blinded":
    case "star.faded":
      return index === -1 ? stars : stars.filter((s) => s.id !== id);
  }
}
