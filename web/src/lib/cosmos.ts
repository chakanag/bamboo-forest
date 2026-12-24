/**
 * 행성계·은하를 화면에 놓는 순수 함수들 (PixiJS와 무관해서 테스트하기 쉽습니다)
 *
 * - 이야기(행성)가 기준 수 이상 모인 별이 행성계입니다.
 * - 사람들이 이은 행성계가 기준 수 이상 이어지면 은하가 되고, 은하에 속한 행성계는
 *   은하 가운데를 중심으로 소용돌이 모양으로 모입니다.
 */

import { excerpt, hashString, seededRandom, starPosition } from "./stars";
import type { Cosmos, Galaxy, Star } from "./types";

/** 서버가 기준을 알려 주지 않았을 때 쓰는 값 (서버 기본값과 같습니다) */
export const DEFAULT_SYSTEM_MIN_PLANETS = 3;

/** 화면에 그리는 행성 수 상한 (이야기가 더 많아도 이만큼만 돕니다) */
export const MAX_DRAWN_PLANETS = 8;

export const EMPTY_COSMOS: Cosmos = {
  links: [],
  galaxies: [],
  system_min_planets: DEFAULT_SYSTEM_MIN_PLANETS,
  galaxy_min_systems: 3,
};

export type Point = { x: number; y: number };

export function planetCount(star: Pick<Star, "planets">): number {
  return Math.max(0, Math.floor(star.planets ?? 0));
}

export function isSystem(star: Pick<Star, "planets" | "status">, minPlanets: number): boolean {
  return star.status !== "blinded" && planetCount(star) >= Math.max(1, minPlanets);
}

/** 별 ID → 속한 은하 */
export function galaxyIndex(cosmos: Cosmos): Map<string, Galaxy> {
  const index = new Map<string, Galaxy>();
  for (const galaxy of cosmos.galaxies) {
    for (const id of galaxy.star_ids) index.set(id, galaxy);
  }
  return index;
}

/** 은하 가운데 (0~1). 위아래 상태줄에 가리지 않게 안쪽에 둡니다. */
export function galaxyCenter(galaxyId: string): Point {
  const rand = seededRandom(hashString(`galaxy:${galaxyId}`));
  return { x: 0.18 + rand() * 0.64, y: 0.25 + rand() * 0.5 };
}

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

/**
 * 은하 안에서 몇 번째 행성계의 자리 (0~1). 가운데에서 바깥으로 소용돌이를 그리며 놓입니다.
 * 은하가 클수록 조금 더 넓게 퍼집니다.
 */
export function galaxyMemberPosition(galaxyId: string, index: number, count: number): Point {
  const center = galaxyCenter(galaxyId);
  const turn = (hashString(galaxyId) % 628) / 100;
  const spread = 0.035 + Math.min(0.05, count * 0.004);
  const r = index === 0 ? 0 : spread * Math.sqrt(index) * 1.15;
  const angle = turn + index * GOLDEN_ANGLE;
  return {
    x: clamp(center.x + Math.cos(angle) * r, 0.04, 0.96),
    y: clamp(center.y + Math.sin(angle) * r * 0.75, 0.1, 0.92),
  };
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

/** 모든 별의 자리 (0~1): 은하에 속한 행성계는 은하로 모이고, 나머지는 원래 자리에 뜹니다. */
export function layoutPositions(
  stars: Pick<Star, "id" | "status">[],
  cosmos: Cosmos,
): Map<string, Point> {
  const positions = new Map<string, Point>();
  const present = new Set(stars.map((s) => s.id));
  for (const galaxy of cosmos.galaxies) {
    const members = galaxy.star_ids.filter((id) => present.has(id));
    members.forEach((id, i) => positions.set(id, galaxyMemberPosition(galaxy.id, i, members.length)));
  }
  for (const star of stars) {
    if (!positions.has(star.id)) positions.set(star.id, starPosition(star));
  }
  return positions;
}

export interface Orbit {
  /** 별 반지름 기준 궤도 반지름 배수 */
  radius: number;
  /** 한 바퀴 도는 속도 (라디안/초) */
  speed: number;
  phase: number;
  /** 행성 크기 (px) */
  size: number;
}

/** 별 둘레를 도는 행성들. 같은 별은 늘 같은 궤도를 그립니다. */
export function planetOrbits(starId: string, planets: number): Orbit[] {
  const n = Math.min(MAX_DRAWN_PLANETS, Math.max(0, Math.floor(planets)));
  const rand = seededRandom(hashString(`orbit:${starId}`));
  const orbits: Orbit[] = [];
  for (let i = 0; i < n; i++) {
    orbits.push({
      radius: 3.2 + i * 1.35 + rand() * 0.5,
      speed: (0.9 / (1 + i * 0.45)) * (rand() < 0.5 ? 1 : 0.8),
      phase: rand() * Math.PI * 2,
      size: 1.1 + rand() * 0.9,
    });
  }
  return orbits;
}

/** 은하 이름: 가장 이야기가 많은 행성계의 첫 글자로 부릅니다. */
export function galaxyLabel(galaxy: Galaxy, stars: Pick<Star, "id" | "content" | "planets" | "status">[]): string {
  const members = stars.filter((s) => galaxy.star_ids.includes(s.id) && s.status !== "blinded");
  const lead = [...members].sort((a, b) => planetCount(b) - planetCount(a))[0];
  const count = galaxy.star_ids.length;
  return lead ? `${excerpt(lead.content, 8)} 은하 · 행성계 ${count}개` : `은하 · 행성계 ${count}개`;
}

/** 은하 하나를 화면에 다 담는 영역 (0~1 좌표) */
export function galaxyBounds(galaxy: Galaxy, positions: Map<string, Point>): { center: Point; span: number } {
  const points = galaxy.star_ids.map((id) => positions.get(id)).filter((p): p is Point => !!p);
  if (points.length === 0) return { center: galaxyCenter(galaxy.id), span: 0.1 };
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  return {
    center: { x: (minX + maxX) / 2, y: (minY + maxY) / 2 },
    span: Math.max(maxX - minX, maxY - minY, 0.08),
  };
}

/** 두 행성계가 서로 허락해 이어졌는지 */
export function areLinked(cosmos: Cosmos, a: string, b: string): boolean {
  return cosmos.links.some((l) => (l.a === a && l.b === b) || (l.a === b && l.b === a));
}

/** 별이 속한 단계: 별, 행성계, 은하의 행성계 */
export function starLevel(
  star: Pick<Star, "id" | "planets" | "status">,
  cosmos: Cosmos,
): "star" | "system" | "galaxy" {
  if (galaxyIndex(cosmos).has(star.id)) return "galaxy";
  return isSystem(star, cosmos.system_min_planets) ? "system" : "star";
}
