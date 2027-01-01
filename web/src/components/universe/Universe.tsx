"use client";

import { useEffect, useRef, useState } from "react";

import { coveredBy } from "@/lib/camera";
import { EMPTY_COSMOS } from "@/lib/cosmos";
import type { Cosmos, LiveStar } from "@/lib/types";
import type { UniverseScene } from "./scene";

interface Props {
  stars: LiveStar[];
  cosmos?: Cosmos;
  selectedId: string | null;
  focusId?: string | null;
  /** 카메라가 다가갈 곳: 별 ID, "galaxy:" + 은하 ID, null이면 우주 전체 */
  zoomTarget?: string | null;
  onSelect(id: string): void;
  onSelectGalaxy?(id: string): void;
}

/** PixiJS 캔버스를 띄우는 자리. PixiJS는 브라우저에서만 불러옵니다. */
export default function Universe({
  stars,
  cosmos = EMPTY_COSMOS,
  selectedId,
  focusId,
  zoomTarget = null,
  onSelect,
  onSelectGalaxy,
}: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<UniverseScene | null>(null);
  const starsRef = useRef(stars);
  const cosmosRef = useRef(cosmos);
  const onSelectRef = useRef(onSelect);
  const onSelectGalaxyRef = useRef(onSelectGalaxy);
  const focusedRef = useRef<string | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);

  useEffect(() => {
    starsRef.current = stars;
    cosmosRef.current = cosmos;
    onSelectRef.current = onSelect;
    onSelectGalaxyRef.current = onSelectGalaxy;
  });

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let cancelled = false;
    let scene: UniverseScene | null = null;

    (async () => {
      try {
        const { UniverseScene } = await import("./scene");
        const created = await UniverseScene.create(host, {
          onSelect: (id) => onSelectRef.current(id),
          onSelectGalaxy: (id) => onSelectGalaxyRef.current?.(id),
          onHover: (id, screen) => setHover(id && screen ? { id, ...screen } : null),
        });
        if (cancelled) {
          created.destroy();
          return;
        }
        scene = created;
        sceneRef.current = created;
        created.sync(starsRef.current, cosmosRef.current);
        setReady(true);
      } catch (e) {
        console.error("별 우주를 그리지 못했어요", e);
        if (!cancelled) setFailed(true);
      }
    })();

    return () => {
      cancelled = true;
      scene?.destroy();
      sceneRef.current = null;
    };
  }, []);

  useEffect(() => {
    sceneRef.current?.sync(stars, cosmos);
  }, [stars, cosmos, ready]);

  // 제목줄과 패널이 가린 자리를 알려 줘서, 들여다보는 별이 그 뒤에 숨지 않게 합니다.
  useEffect(() => {
    const host = hostRef.current;
    const home = host?.parentElement;
    if (!ready || !host || !home) return;
    const measure = () => {
      const box = (selector: string) => home.querySelector(selector)?.getBoundingClientRect() ?? null;
      const topbar = box(":scope > .topbar");
      // 휴대폰에서 패널이 별 자리까지 올라오지 않게 높이를 정하는 데 씁니다 (globals.css의 .panel).
      if (topbar) home.style.setProperty("--topbar-height", `${Math.ceil(topbar.height)}px`);
      const panel = box(":scope > .panel");
      sceneRef.current?.setInsets(coveredBy(host.getBoundingClientRect(), topbar, panel));
    };
    const sizes = new ResizeObserver(measure);
    const watch = () => {
      sizes.disconnect();
      sizes.observe(host);
      for (const el of home.querySelectorAll(":scope > .topbar, :scope > .panel")) sizes.observe(el);
      measure();
    };
    const children = new MutationObserver(watch);
    children.observe(home, { childList: true });
    watch();
    return () => {
      children.disconnect();
      sizes.disconnect();
    };
  }, [ready]);

  useEffect(() => {
    if (!ready) return;
    sceneRef.current?.zoomTo(zoomTarget);
  }, [zoomTarget, ready]);

  useEffect(() => {
    sceneRef.current?.select(selectedId);
  }, [selectedId, ready]);

  useEffect(() => {
    if (!ready || !focusId || focusedRef.current === focusId) return;
    if (!stars.some((s) => s.id === focusId)) return;
    sceneRef.current?.focus(focusId);
    focusedRef.current = focusId;
  }, [focusId, stars, ready]);

  const hovered = hover ? stars.find((s) => s.id === hover.id) : null;

  return (
    <div className="universe" ref={hostRef}>
      {failed && (
        <p className="universe-fallback">
          이 브라우저에서는 별 우주를 그릴 수 없어요. 목록으로 보기를 눌러 주세요.
        </p>
      )}
      {hovered && hover && (
        <div className="star-tooltip" style={{ left: hover.x, top: hover.y }} role="presentation">
          {hovered.status === "blinded" ? "가려진 별" : hovered.content.slice(0, 40)}
          {hovered.content.length > 40 && hovered.status !== "blinded" ? "…" : ""}
        </div>
      )}
    </div>
  );
}
