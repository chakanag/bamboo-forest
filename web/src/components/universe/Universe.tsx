"use client";

import { useEffect, useRef, useState } from "react";

import type { LiveStar } from "@/lib/types";
import type { UniverseScene } from "./scene";

interface Props {
  stars: LiveStar[];
  selectedId: string | null;
  focusId?: string | null;
  onSelect(id: string): void;
}

/** PixiJS 캔버스를 띄우는 자리. PixiJS는 브라우저에서만 불러옵니다. */
export default function Universe({ stars, selectedId, focusId, onSelect }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<UniverseScene | null>(null);
  const starsRef = useRef(stars);
  const onSelectRef = useRef(onSelect);
  const focusedRef = useRef<string | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);

  useEffect(() => {
    starsRef.current = stars;
    onSelectRef.current = onSelect;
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
          onHover: (id, screen) => setHover(id && screen ? { id, ...screen } : null),
        });
        if (cancelled) {
          created.destroy();
          return;
        }
        scene = created;
        sceneRef.current = created;
        created.sync(starsRef.current);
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
    sceneRef.current?.sync(stars);
  }, [stars, ready]);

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
