/**
 * 별의 작별: 남은 시간이 0초가 된 별은 별똥별처럼 떨어집니다.
 *
 * 언제 떠나보낼지, 어떤 모습으로 떠나보낼지 정하는 순수 함수들입니다.
 * (PixiJS·React와 무관해서 테스트하기 쉽습니다)
 */

import { hashString, remainingSeconds } from "./stars";
import type { LiveStar } from "./types";

/**
 * 0초가 된 뒤 떠나보내기 전에 잠깐 기다리는 시간. 마지막 순간의 공감·이야기로 수명이 늘었다는
 * 실시간 소식이 도착할 틈이고, 서버가 남은 시간을 초 단위로 반올림해 생기는 차이도 덮습니다.
 */
export const FAREWELL_GRACE_MS = 700;

/** 0초에서 이만큼 안쪽일 때만 "방금 수명이 다했다"고 봅니다. */
export const JUST_EXPIRED_MS = 8_000;

/** 서버에 다시 물어보는 간격의 하한 (별이 줄줄이 떨어질 때 요청이 몰리지 않게) */
export const CONFIRM_GAP_MS = 3_000;

/** 수명이 다한 시각 (밀리초). 영원히 남는 별은 Infinity. */
export function expiresAtMs(star: LiveStar): number {
  if (star.status === "permanent") return Infinity;
  return star.fetchedAt + star.ttl_seconds * 1000;
}

/** 기다리는 시간까지 지나, 이제 떠나보내도 되는 별 */
export function isDue(star: LiveStar, now = Date.now()): boolean {
  return now >= expiresAtMs(star) + FAREWELL_GRACE_MS;
}

/** 다음 별을 떠나보낼 때까지 남은 시간 (밀리초). 떠날 별이 없으면 null. */
export function nextDueIn(stars: LiveStar[], now = Date.now()): number | null {
  let earliest = Infinity;
  for (const s of stars) earliest = Math.min(earliest, expiresAtMs(s));
  return earliest === Infinity ? null : Math.max(0, earliest + FAREWELL_GRACE_MS - now);
}

/**
 * 떠나보낼 때가 된 별을 화면이 스스로 뺄지, 서버에 먼저 확인할지 정합니다.
 * 실시간 연결이 있으면 수명이 늘어난 소식을 이미 받았을 테니 바로 뺍니다. 연결이 없거나,
 * 다른 탭을 보다 온 것처럼 0초를 한참 지났으면 그사이 늘어났을 수 있어서 먼저 확인합니다.
 */
export function settleStars(
  stars: LiveStar[],
  live: boolean,
  now = Date.now(),
): { stars: LiveStar[]; confirm: boolean } {
  const due = stars.filter((s) => isDue(s, now));
  if (due.length === 0) return { stars, confirm: false };
  const sure = new Set(
    live ? due.filter((s) => now - expiresAtMs(s) <= JUST_EXPIRED_MS).map((s) => s.id) : [],
  );
  return {
    stars: sure.size > 0 ? stars.filter((s) => !sure.has(s.id)) : stars,
    confirm: sure.size < due.length,
  };
}

export type Farewell = "fall" | "fade";

/**
 * 목록에서 빠진 별이 떠나는 모습.
 * - fall: 방금 수명이 다한 별. 별똥별처럼 떨어집니다.
 * - fade: 그 밖의 모든 경우. 시간이 남아 있는데 빠진 별(관리자가 지움, 신고로 가려짐,
 *   탈퇴하며 지움)과 한참 전에 끝난 별은 조용히 흐려집니다.
 */
export function farewellOf(star: LiveStar, now = Date.now(), reducedMotion = false): Farewell {
  if (reducedMotion || star.status !== "active") return "fade";
  return Math.abs(now - expiresAtMs(star)) <= JUST_EXPIRED_MS ? "fall" : "fade";
}

export const FADE_MS = 900;
export const FALL_MS = 1_900;
/** 떨어지기 전에 마지막으로 밝아지며 행성(이야기)을 끌어안는 구간의 비율 */
export const GATHER_PART = 0.3;

/** 한꺼번에 떨어지는 별 사이의 간격과, 한 번에 별똥별로 그리는 수 */
export const FALL_STAGGER_MS = 140;
export const MAX_FALLING = 20;

/** 떨어지는 방향 (라디안). 화면 가운데 쪽 아래로 떨어지고, 별마다 기울기가 조금씩 다릅니다. */
export function fallAngle(starId: string, x: number): number {
  const slope = ((28 + (hashString(`fall:${starId}`) % 18)) * Math.PI) / 180;
  return x > 0.5 ? Math.PI - slope : slope;
}

export interface FallFrame {
  /** 떨어진 거리 (전체 거리의 0~1) */
  travel: number;
  /** 꼬리 길이 (전체 거리의 배수) */
  tail: number;
  alpha: number;
  /** 별 머리의 크기 배수 */
  size: number;
  /** 행성이 궤도에 남아 있는 정도. 1이면 제 궤도, 0이면 별에 다 모임 */
  orbit: number;
}

/** 떨어지기 시작한 지 k(0~1)만큼 지났을 때의 모습. fromAlpha는 떠나기 직전의 밝기입니다. */
export function fallFrame(k: number, fromAlpha: number): FallFrame {
  if (k < GATHER_PART) {
    const g = Math.max(0, k / GATHER_PART);
    const ease = g * g * (3 - 2 * g);
    return {
      travel: 0,
      tail: 0,
      alpha: fromAlpha + (1 - fromAlpha) * ease,
      size: 1 + 0.35 * ease,
      orbit: 1 - ease,
    };
  }
  const f = Math.min(1, (k - GATHER_PART) / (1 - GATHER_PART));
  const travel = f ** 1.6;
  const fadeOut = f < 0.55 ? 1 : 1 - (f - 0.55) / 0.45;
  return {
    travel,
    tail: Math.min(travel, 0.42 * Math.sin(Math.PI * Math.min(1, 0.12 + f * 0.88))),
    alpha: Math.max(0, fadeOut),
    size: 1.35 - 0.85 * f,
    orbit: 0,
  };
}

/** 목록에 다시 붙여도 되는 별인지 (방금 떨어진 별이 되살아나지 않게) */
export function stillAlive(star: LiveStar, now = Date.now()): boolean {
  return remainingSeconds(star, now) > 0;
}
