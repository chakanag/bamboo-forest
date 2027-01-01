/**
 * 들여다보는 별을 화면 어디에 둘지 정하는 순수 함수들 (PixiJS와 무관해서 테스트하기 쉽습니다)
 *
 * 별은 되도록 화면 가운데에 둡니다. 하늘 끝의 별은 우주 가장자리에 걸려 가운데로 오지 못하는데,
 * 그 자리가 제목줄이나 별 패널 뒤라면 가려지지 않는 곳까지만 더 옮깁니다.
 */

/** 화면 가장자리에서 제목줄·패널이 가린 너비 (px) */
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export const NO_INSETS: Insets = { top: 0, right: 0, bottom: 0, left: 0 };

/** 별과 제목줄·패널 사이에 두는 여유 (px). 남는 자리가 좁으면 한가운데에 둡니다. */
export const STAR_MARGIN = 48;

interface Size {
  w: number;
  h: number;
}

export interface Aim {
  /** 화면 가운데에 올 월드 좌표 (확대 전 픽셀) */
  cx: number;
  cy: number;
  /** 우주 가장자리를 넘어 더 움직여야 하는 거리 (화면 픽셀) */
  slack: Insets;
}

function aimAxis(p: number, zoom: number, screen: number, world: number, lo: number, hi: number) {
  const end = screen - world * zoom;
  const centered = Math.min(0, Math.max(end, screen / 2 - p * zoom));
  const at = centered + p * zoom;
  const margin = Math.max(0, Math.min(STAR_MARGIN, (hi - lo) / 2));
  const want = hi > lo ? Math.min(hi - margin, Math.max(lo + margin, at)) : (lo + hi) / 2;
  const offset = centered + want - at;
  return {
    center: (screen / 2 - offset) / zoom,
    before: Math.max(0, offset),
    after: Math.max(0, end - offset),
  };
}

/** 월드 좌표 point를 zoom배로 들여다볼 때의 카메라 자리 */
export function aimAt(
  point: { x: number; y: number },
  zoom: number,
  screen: Size,
  world: Size,
  insets: Insets,
): Aim {
  const x = aimAxis(point.x, zoom, screen.w, world.w, insets.left, screen.w - insets.right);
  const y = aimAxis(point.y, zoom, screen.h, world.h, insets.top, screen.h - insets.bottom);
  return {
    cx: x.center,
    cy: y.center,
    slack: { left: x.before, right: x.after, top: y.before, bottom: y.after },
  };
}

type Box = Pick<DOMRect, "top" | "right" | "bottom" | "left" | "width">;

/** 제목줄과 패널이 우주 화면(host)을 가린 만큼. 휴대폰 패널은 아래를, 넓은 화면 패널은 오른쪽을 가립니다. */
export function coveredBy(host: Box, topbar: Box | null, panel: Box | null): Insets {
  const insets = { ...NO_INSETS };
  if (topbar) insets.top = Math.max(0, topbar.bottom - host.top);
  if (panel) {
    if (panel.width > host.width * 0.6) insets.bottom = Math.max(0, host.bottom - panel.top);
    else insets.right = Math.max(0, host.right - panel.left);
  }
  return insets;
}
