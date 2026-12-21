/**
 * 별 하나를 어디에, 얼마나 밝게 그릴지 정하는 순수 함수들 (PixiJS와 무관해서 테스트하기 쉽습니다)
 */

import type { LiveStar, Star } from "./types";

/** 문자열 → 32비트 해시 (FNV-1a). 같은 별은 늘 같은 자리에 뜹니다. */
export function hashString(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** 시드 하나로 0~1 난수를 계속 뽑는 작은 생성기 (mulberry32) */
export function seededRandom(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * 우주 안의 자리 (0~1 정규화 좌표). 영원히 남는 별은 가운데 띠에 모여 별자리가 됩니다.
 * 떠 있는 별은 위쪽 제목줄과 아래 상태줄에 가리지 않도록 위아래를 조금 비웁니다.
 */
export function starPosition(star: Pick<Star, "id" | "status">): { x: number; y: number } {
  const rand = seededRandom(hashString(star.id));
  if (star.status === "permanent") {
    return { x: 0.08 + rand() * 0.84, y: 0.35 + rand() * 0.3 };
  }
  return { x: 0.05 + rand() * 0.9, y: 0.12 + rand() * 0.78 };
}

/**
 * 별 수에 맞춘 우주 넓이 (화면의 몇 배인지). 별이 적을 때는 화면 하나에 다 보이고,
 * 많아지면 넓어져서 끌어서 둘러봅니다. 단계로만 바뀌어서 별이 자꾸 자리를 옮기지 않아요.
 */
export function worldScale(starCount: number): number {
  if (starCount <= 40) return 1;
  if (starCount <= 160) return 1.5;
  if (starCount <= 400) return 2;
  return 2.5;
}

/** 지금 남은 수명(초). 영원히 남는 별은 Infinity. */
export function remainingSeconds(star: LiveStar, now = Date.now()): number {
  if (star.status === "permanent") return Infinity;
  const elapsed = (now - star.fetchedAt) / 1000;
  return Math.max(0, star.ttl_seconds - elapsed);
}

/** 별의 반지름(px). 밝을수록 커집니다. 갓 태어난 별도 배경 먼지보다 또렷하게 보여야 합니다. */
export function starRadius(star: Pick<Star, "brightness" | "status">): number {
  if (star.status === "permanent") return 5;
  return 2.8 + Math.min(1, Math.max(0, star.brightness)) * 3.2;
}

/** 별의 기본 불투명도. 사라질 때가 가까울수록 흐려집니다. */
export function starAlpha(star: LiveStar, now = Date.now()): number {
  if (star.status === "permanent") return 1;
  if (star.status === "blinded") return 0.25;
  const left = remainingSeconds(star, now);
  const fade = Math.min(1, left / 120); // 마지막 2분 동안 흐려짐
  return 0.2 + 0.8 * fade;
}

/** 남은 시간을 짧은 한국어로: "9분 12초", "2시간 3분", "곧 사라져요" */
export function formatRemaining(seconds: number): string {
  if (!Number.isFinite(seconds)) return "영원히 남아요";
  const s = Math.floor(seconds);
  if (s <= 0) return "사라졌어요";
  if (s < 10) return "곧 사라져요";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return m > 0 ? `${h}시간 ${m}분` : `${h}시간`;
  if (m > 0) return sec > 0 ? `${m}분 ${sec}초` : `${m}분`;
  return `${sec}초`;
}

/** 서버 응답 별들을 받은 시각과 묶어 화면용으로 바꿉니다. 같은 id는 하나만 남깁니다. */
export function toLiveStars(lists: Star[][], fetchedAt = Date.now()): LiveStar[] {
  const byId = new Map<string, LiveStar>();
  for (const list of lists) {
    for (const s of list) {
      if (s.status === "expired") continue;
      byId.set(s.id, { ...s, fetchedAt });
    }
  }
  return [...byId.values()];
}

/** 영원히 남는 별끼리 가까운 별과 이어 별자리 선을 만듭니다 (각 별에서 가장 가까운 1개). */
export function constellationEdges(points: { id: string; x: number; y: number }[]): [string, string][] {
  const edges = new Set<string>();
  const out: [string, string][] = [];
  for (const a of points) {
    let best: { id: string; d: number } | null = null;
    for (const b of points) {
      if (a.id === b.id) continue;
      const d = (a.x - b.x) ** 2 + (a.y - b.y) ** 2;
      if (!best || d < best.d) best = { id: b.id, d };
    }
    if (best) {
      const key = [a.id, best.id].sort().join("|");
      if (!edges.has(key)) {
        edges.add(key);
        out.push([a.id, best.id].sort() as [string, string]);
      }
    }
  }
  return out;
}

/** 별자리 화면에서 쓸 자리 (0~1). 우주 화면의 가운데 띠와 달리 화면 전체에 펼칩니다. */
export function constellationPosition(id: string): { x: number; y: number } {
  const rand = seededRandom(hashString(`constellation:${id}`));
  return { x: 0.06 + rand() * 0.88, y: 0.1 + rand() * 0.8 };
}

/** 글을 미리보기 길이로 자릅니다 (글자 단위, 이모지가 깨지지 않게). */
export function excerpt(text: string, max: number): string {
  const chars = Array.from(text.replace(/\s+/g, " ").trim());
  return chars.length > max ? `${chars.slice(0, max).join("")}…` : chars.join("");
}
