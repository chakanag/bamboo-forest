import { describe, expect, it } from "vitest";

import { watchPageZoom } from "./pageZoom";

function fakeWindow(scale: number) {
  const viewport = Object.assign(new EventTarget(), { scale });
  return { viewport, win: { visualViewport: viewport, document } as unknown as Window };
}

const zoomed = () => document.documentElement.hasAttribute("data-zoomed");

describe("watchPageZoom", () => {
  it("확대되면 표시하고, 원래 크기로 돌아오면 지운다", () => {
    const { viewport, win } = fakeWindow(1);
    const stop = watchPageZoom(win);
    expect(zoomed()).toBe(false);

    viewport.scale = 1.25;
    viewport.dispatchEvent(new Event("resize"));
    expect(zoomed()).toBe(true);

    viewport.scale = 1.0001;
    viewport.dispatchEvent(new Event("resize"));
    expect(zoomed()).toBe(false);
    stop();
  });

  it("그만 보면 표시를 지우고 더 바꾸지 않는다", () => {
    const { viewport, win } = fakeWindow(2);
    const stop = watchPageZoom(win);
    expect(zoomed()).toBe(true);
    stop();
    expect(zoomed()).toBe(false);
    viewport.dispatchEvent(new Event("resize"));
    expect(zoomed()).toBe(false);
  });

  it("visualViewport가 없는 브라우저에서도 멈추지 않는다", () => {
    expect(() => watchPageZoom({ document } as unknown as Window)()).not.toThrow();
  });
});
