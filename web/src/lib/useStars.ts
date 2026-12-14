"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getApi } from "./api";
import { toLiveStars } from "./stars";
import type { LiveStar, Star } from "./types";

const REFRESH_MS = 20_000;

/** 살아 있는 별과 영원히 남는 별을 함께 불러오고, 20초마다 새로 고칩니다. */
export function useStars() {
  const [stars, setStars] = useState<LiveStar[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const local = useRef(new Map<string, LiveStar>());

  const refresh = useCallback(async () => {
    try {
      const api = getApi();
      const [active, permanent] = await Promise.all([api.listActive(), api.listPermanent()]);
      const fresh = toLiveStars([permanent.posts, active.posts]);
      // 방금 띄운 별이 목록에 아직 없으면 잠깐 유지합니다.
      const ids = new Set(fresh.map((s) => s.id));
      for (const [id, s] of local.current) {
        if (ids.has(id) || Date.now() - s.fetchedAt > REFRESH_MS * 2) local.current.delete(id);
        else fresh.push(s);
      }
      setStars(fresh);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "별을 불러오지 못했어요.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // 처음 한 번 바로 불러오고, 이후 주기적으로 새로 고칩니다.
    const first = setTimeout(refresh, 0);
    const timer = setInterval(refresh, REFRESH_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);

  /** 방금 만들었거나 새로 받은 별 하나를 목록에 반영합니다. */
  const upsert = useCallback((star: Star) => {
    const live: LiveStar = { ...star, fetchedAt: Date.now() };
    local.current.set(star.id, live);
    setStars((prev) => [...prev.filter((s) => s.id !== star.id), live]);
  }, []);

  return { stars, error, loading, refresh, upsert };
}
