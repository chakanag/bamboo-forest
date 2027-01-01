import { describe, expect, it } from "vitest";

import { NO_INSETS, STAR_MARGIN, aimAt, coveredBy, type Insets } from "./camera";

const ZOOM = 2.4;
const phone = { w: 390, h: 844 };
const desktop = { w: 1440, h: 900 };

/** 카메라가 도착했을 때 별이 놓이는 화면 좌표 */
function onScreen(point: { x: number; y: number }, screen: { w: number; h: number }, insets: Insets, zoom = ZOOM) {
  const aim = aimAt(point, zoom, screen, screen, insets);
  return {
    x: screen.w / 2 + (point.x - aim.cx) * zoom,
    y: screen.h / 2 + (point.y - aim.cy) * zoom,
    slack: aim.slack,
  };
}

const at = (fx: number, fy: number, s: { w: number; h: number }) => ({ x: fx * s.w, y: fy * s.h });

describe("aimAt", () => {
  it("가려지지 않는 별은 예전처럼 가운데에 두고 가장자리를 넘지 않는다", () => {
    const p = onScreen(at(0.5, 0.5, phone), phone, { ...NO_INSETS, top: 200 });
    expect(p.x).toBeCloseTo(195);
    expect(p.y).toBeCloseTo(422);
    expect(p.slack).toEqual(NO_INSETS);
  });

  it("하늘 어디에 있어도 제목줄과 패널 사이에 보인다", () => {
    for (const insets of [
      { ...NO_INSETS, top: 250 },
      { ...NO_INSETS, top: 270, bottom: 506 },
    ]) {
      for (const fx of [0.05, 0.5, 0.95]) {
        for (const fy of [0.1, 0.12, 0.3, 0.5, 0.7, 0.9]) {
          const p = onScreen(at(fx, fy, phone), phone, insets);
          expect(p.y).toBeGreaterThan(insets.top);
          expect(p.y).toBeLessThan(phone.h - insets.bottom);
          expect(p.x).toBeGreaterThanOrEqual(STAR_MARGIN - 0.001);
          expect(p.x).toBeLessThanOrEqual(phone.w - STAR_MARGIN + 0.001);
        }
      }
    }
  });

  it("넓은 화면에서는 오른쪽 끝 별만 패널 왼쪽으로 옮긴다", () => {
    const insets = { ...NO_INSETS, top: 90, right: 368 };
    expect(onScreen(at(0.95, 0.5, desktop), desktop, insets).x).toBeCloseTo(1440 - 368 - STAR_MARGIN);
    expect(onScreen(at(0.5, 0.5, desktop), desktop, insets).x).toBeCloseTo(720);
  });

  it("남는 자리가 없으면 그 사이에 둔다", () => {
    const p = onScreen(at(0.5, 0.1, phone), phone, { ...NO_INSETS, top: 500, bottom: 400 });
    expect(p.y).toBeCloseTo((500 + 444) / 2);
  });
});

describe("coveredBy", () => {
  const box = (left: number, top: number, width: number, height: number) => ({
    left,
    top,
    width,
    right: left + width,
    bottom: top + height,
  });

  it("휴대폰 패널은 아래를, 넓은 화면 패널은 오른쪽을 가린다", () => {
    expect(coveredBy(box(0, 0, 390, 844), box(0, 0, 390, 200), box(8, 400, 374, 436))).toEqual({
      top: 200,
      right: 0,
      bottom: 444,
      left: 0,
    });
    expect(coveredBy(box(0, 0, 1440, 900), box(0, 0, 1440, 90), box(1072, 88, 352, 500))).toEqual({
      top: 90,
      right: 368,
      bottom: 0,
      left: 0,
    });
  });

  it("아무것도 없으면 가린 곳도 없다", () => {
    expect(coveredBy(box(0, 0, 390, 844), null, null)).toEqual(NO_INSETS);
  });
});
