"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getApi } from "./api";
import { EMPTY_COSMOS } from "./cosmos";
import { STAR_EVENT_TYPES, applyStarEvent, parseStarEvent } from "./events";
import { CONFIRM_GAP_MS, nextDueIn, settleStars, stillAlive } from "./farewell";
import { toLiveStars } from "./stars";
import type { Cosmos, LiveStar, Star } from "./types";

/** 실시간 연결이 없을 때 목록을 새로 고치는 간격 */
const REFRESH_MS = 20_000;
/** setTimeout이 다룰 수 있는 범위 안에서 다시 재는 간격 */
const MAX_TIMER_MS = 60 * 60 * 1000;
/** 실시간 연결이 있을 때도 놓친 변화를 맞추려고 가끔 새로 고칩니다. */
const LIVE_REFRESH_MS = 120_000;

/**
 * 살아 있는 별과 영원히 남는 별을 불러오고, 실시간 이벤트(SSE)로 바로바로 반영합니다.
 * 브라우저가 SSE를 못 쓰거나 연결이 끊기면 20초마다 새로 고칩니다.
 */
export function useStars() {
  const [stars, setStars] = useState<LiveStar[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [live, setLive] = useState(false);
  const [cosmos, setCosmos] = useState<Cosmos>(EMPTY_COSMOS);
  const local = useRef(new Map<string, LiveStar>());
  const lastConfirm = useRef(0);

  /** 행성계 사이의 선과 은하. 못 읽어도(이전 서버 등) 별 화면은 그대로 씁니다. */
  const refreshCosmos = useCallback(async () => {
    try {
      setCosmos(await getApi().cosmos());
    } catch {
      // 다음 새로 고침에 다시 시도합니다.
    }
  }, []);

  const refresh = useCallback(async () => {
    try {
      const api = getApi();
      const [active, permanent] = await Promise.all([api.listActive(), api.listPermanent()]);
      const fresh = toLiveStars([permanent.posts, active.posts]);
      // 방금 띄운 별이 목록에 아직 없으면 잠깐 유지합니다.
      const ids = new Set(fresh.map((s) => s.id));
      for (const [id, s] of local.current) {
        const stale = Date.now() - s.fetchedAt > REFRESH_MS * 2;
        if (ids.has(id) || stale || !stillAlive(s)) local.current.delete(id);
        else fresh.push(s);
      }
      setStars(fresh);
      setError(null);
      void refreshCosmos();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "별을 불러오지 못했어요.");
    } finally {
      setLoading(false);
    }
  }, [refreshCosmos]);

  // 처음 한 번 바로 불러오고, 화면으로 돌아올 때마다 새로 고칩니다.
  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearTimeout(first);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);

  // 주기적 새로 고침 (실시간 연결이 있으면 드물게)
  useEffect(() => {
    const timer = setInterval(refresh, live ? LIVE_REFRESH_MS : REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh, live]);

  // 남은 시간이 0초가 된 별을 떠나보냅니다. 수명이 늘었을 수 있으면 서버에 먼저 확인합니다.
  useEffect(() => {
    const due = nextDueIn(stars);
    if (due === null) return;
    let timer: ReturnType<typeof setTimeout>;
    const settle = () => {
      const settled = settleStars(stars, live);
      if (settled.stars !== stars) {
        const left = new Set(settled.stars.map((s) => s.id));
        const gone = new Set(stars.filter((s) => !left.has(s.id)).map((s) => s.id));
        for (const id of gone) local.current.delete(id);
        // 그사이 수명이 늘어난 별은 빼지 않습니다.
        setStars((prev) => prev.filter((s) => !gone.has(s.id) || stillAlive(s)));
      }
      if (settled.confirm) {
        const wait = lastConfirm.current + CONFIRM_GAP_MS - Date.now();
        if (wait > 0) {
          timer = setTimeout(settle, wait);
        } else {
          lastConfirm.current = Date.now();
          void refresh();
        }
      }
    };
    timer = setTimeout(settle, Math.min(MAX_TIMER_MS, due));
    return () => clearTimeout(timer);
  }, [stars, live, refresh]);

  // 실시간 구독 (브라우저가 끊긴 연결을 알아서 다시 잇습니다)
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.EventSource === "undefined") return;
    const source = new window.EventSource(getApi().streamUrl());
    let connectedBefore = false;

    const onStarEvent = (type: string) => (e: Event) => {
      const event = parseStarEvent(type, (e as MessageEvent<string>).data);
      if (!event) return;
      if (event.type === "star.blinded" || event.type === "star.faded") {
        local.current.delete(event.data.id);
      }
      setStars((prev) => applyStarEvent(prev, event));
    };
    const handlers = STAR_EVENT_TYPES.map((type) => [type, onStarEvent(type)] as const);
    for (const [type, handler] of handlers) source.addEventListener(type, handler);

    const onReady = () => {
      setLive(true);
      // 다시 연결됐으면 끊긴 동안 놓친 변화를 맞춥니다.
      if (connectedBefore) refresh();
      connectedBefore = true;
    };
    const onResync = () => refresh();
    const onCosmos = () => void refreshCosmos();
    source.addEventListener("cosmos.updated", onCosmos);
    const onError = () => setLive(false);
    source.addEventListener("ready", onReady);
    source.addEventListener("resync", onResync);
    source.addEventListener("error", onError);

    return () => {
      for (const [type, handler] of handlers) source.removeEventListener(type, handler);
      source.removeEventListener("ready", onReady);
      source.removeEventListener("resync", onResync);
      source.removeEventListener("cosmos.updated", onCosmos);
      source.removeEventListener("error", onError);
      source.close();
    };
  }, [refresh, refreshCosmos]);

  /** 방금 만들었거나 새로 받은 별 하나를 목록에 반영합니다. */
  const upsert = useCallback((star: Star) => {
    const liveStar: LiveStar = { ...star, fetchedAt: Date.now() };
    local.current.set(star.id, liveStar);
    setStars((prev) => [...prev.filter((s) => s.id !== star.id), liveStar]);
  }, []);

  /** 별 하나의 바뀐 값만 덮습니다 (이야기가 달려 이야기 수·수명이 바뀌었을 때 등). */
  const patch = useCallback((id: string, changes: Partial<Star>) => {
    setStars((prev) =>
      prev.map((s) =>
        s.id === id
          ? {
              ...s,
              ...changes,
              fetchedAt: changes.ttl_seconds !== undefined ? Date.now() : s.fetchedAt,
            }
          : s,
      ),
    );
  }, []);

  return { stars, cosmos, error, loading, live, refresh, refreshCosmos, upsert, patch };
}
