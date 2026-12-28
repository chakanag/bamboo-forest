/**
 * 브라우저가 화면을 확대했는지 <html data-zoomed>로 표시합니다.
 *
 * 우주 화면은 별을 끌어 움직이려고 브라우저의 손가락 이동·확대를 막아 둡니다(touch-action: none).
 * 그래서 화면이 확대된 채로는 옮기거나 되돌릴 방법이 없어, 확대된 동안만 globals.css가 다시 풀어 줍니다.
 */

/** 축소로 돌아올 때의 미세한 오차(1.0001 같은 값)는 확대로 보지 않습니다. */
const ZOOMED = 1.01;

export function watchPageZoom(win: Window = window): () => void {
  const viewport = win.visualViewport;
  if (!viewport) return () => {};
  const root = win.document.documentElement;
  const update = () => root.toggleAttribute("data-zoomed", viewport.scale > ZOOMED);
  update();
  viewport.addEventListener("resize", update);
  return () => {
    viewport.removeEventListener("resize", update);
    root.removeAttribute("data-zoomed");
  };
}
