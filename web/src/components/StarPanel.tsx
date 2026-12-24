"use client";

import { useEffect, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { starUrl } from "@/lib/site";
import { formatRemaining, remainingSeconds } from "@/lib/stars";
import { DEFAULT_SYSTEM_MIN_PLANETS, isSystem } from "@/lib/cosmos";
import type { LiveStar, Star, SupportNotice } from "@/lib/types";
import { useNow } from "@/lib/useNow";
import StoriesSection from "./StoriesSection";

interface Props {
  starId: string;
  initial?: LiveStar;
  /** 행성계가 되는 이야기 수 */
  minPlanets?: number;
  /** 은하에 속한 행성계면 은하 이름 */
  galaxyName?: string | null;
  onClose(): void;
  onChange(star: Star): void;
  /** 별의 일부 값만 바뀌었을 때 (이야기 수 등) */
  onPatch?(id: string, changes: Partial<Star>): void;
  onSupport?(notice: SupportNotice): void;
  /** 행성계 아래에 붙일 내용 (행성계 잇기 등) */
  children?: React.ReactNode;
}

/** 별 하나의 자세한 모습과 공감·신고·공유 */
export default function StarPanel({
  starId,
  initial,
  minPlanets = DEFAULT_SYSTEM_MIN_PLANETS,
  galaxyName = null,
  onClose,
  onChange,
  onPatch,
  onSupport,
  children,
}: Props) {
  const [star, setStar] = useState<LiveStar | null>(initial ?? null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"recommend" | "report" | null>(null);
  const now = useNow();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const api = getApi();
      // 토큰이 있어야 조회가 별의 밝기에 반영돼요. 못 받으면 그냥 읽기만 합니다.
      await api.ensureToken().catch(() => null);
      try {
        const fresh = await api.getStar(starId);
        if (cancelled) return;
        setStar({ ...fresh, fetchedAt: Date.now() });
        setLoadError(null);
        onChange(fresh);
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 404) setLoadError("이미 사라진 별이에요.");
        else setLoadError(e instanceof ApiError ? e.message : "별을 불러오지 못했어요.");
      }
    })();
    return () => {
      cancelled = true;
    };
    // onChange는 부모가 매번 새로 만들 수 있어서 별 id가 바뀔 때만 다시 불러옵니다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [starId]);

  async function recommend() {
    if (!star) return;
    setBusy("recommend");
    setNotice(null);
    try {
      const r = await getApi().recommend(star.id);
      const next: LiveStar = {
        ...star,
        recommendations: r.recommendations,
        score: r.score,
        brightness: r.brightness,
        ttl_seconds: r.ttl_seconds,
        status: r.is_permanent ? "permanent" : star.status,
        fetchedAt: Date.now(),
      };
      setStar(next);
      onChange(next);
      setNotice(r.message ?? "공감했어요. 별이 조금 더 밝아졌어요.");
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "공감하지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  async function report() {
    if (!star) return;
    if (!window.confirm("이 별을 신고할까요? 신고가 많이 모이면 별이 가려져요.")) return;
    setBusy("report");
    setNotice(null);
    try {
      const r = await getApi().report(star.id);
      setStar({ ...star, reports: r.reports });
      setNotice(r.message ?? "신고했어요.");
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "신고하지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  async function share() {
    if (!star) return;
    const url = starUrl(star.id);
    try {
      if (navigator.share) {
        await navigator.share({ title: "별 하나", url });
        return;
      }
      await navigator.clipboard.writeText(url);
      setNotice("링크를 복사했어요.");
    } catch {
      setNotice(url);
    }
  }

  function patchStar(changes: Partial<Star>) {
    setStar((prev) =>
      prev
        ? {
            ...prev,
            ...changes,
            fetchedAt: changes.ttl_seconds !== undefined ? Date.now() : prev.fetchedAt,
          }
        : prev,
    );
    onPatch?.(starId, changes);
  }

  // 다른 사람의 공감·이야기로 수명이 늘었으면(목록의 값이 더 새로우면) 그 값을 따라갑니다.
  if (star && initial && initial.fetchedAt > star.fetchedAt) {
    setStar({ ...initial, content: star.content });
  }

  const left = star ? remainingSeconds(star, now) : 0;
  // 다른 사람이 이야기를 이어 써서 목록(실시간 이벤트)의 이야기 수가 바뀌면 그 값을 씁니다.
  const shown: LiveStar | null =
    star && initial?.planets !== undefined ? { ...star, planets: initial.planets } : star;
  const permanent = star?.status === "permanent";
  const blinded = star?.status === "blinded";
  // 0초가 됐고 우주에서도 떨어진 별
  const gone = !!star && !initial && !permanent && !blinded && left <= 0;

  return (
    <aside className="panel" aria-label="별 자세히 보기">
      <button className="panel-close" onClick={onClose} aria-label="닫기">
        ×
      </button>

      {!star && !loadError && <p className="muted">별을 불러오는 중…</p>}
      {loadError && !star && <p className="muted">{loadError}</p>}

      {star && (
        <>
          <p className="panel-kind">
            {permanent ? "영원히 남는 별" : blinded ? "가려진 별" : gone ? "떨어진 별" : "떠 있는 별"}
            {shown && isSystem(shown, minPlanets) && <span className="kind-badge">행성계</span>}
            {galaxyName && <span className="kind-badge galaxy">{galaxyName}</span>}
          </p>
          <p className="panel-content">
            {blinded ? "신고가 많이 모여 가려진 별이에요." : star.content}
          </p>
          {star.tags.length > 0 && !blinded && (
            <ul className="tags">
              {star.tags.map((t) => (
                <li key={t}>#{t}</li>
              ))}
            </ul>
          )}

          <dl className="stats">
            <div>
              <dt>남은 시간</dt>
              <dd>
                {permanent ? "영원히 남아요" : left < 10 && !gone ? "곧 사라져요" : formatRemaining(left)}
              </dd>
            </div>
            <div>
              <dt>공감</dt>
              <dd>{star.recommendations}</dd>
            </div>
            <div>
              <dt>본 사람</dt>
              <dd>{star.views}</dd>
            </div>
          </dl>

          {!permanent && (
            <div className="meter" aria-label={`영원히 남기까지 ${Math.round(star.brightness * 100)}%`}>
              <div className="meter-fill" style={{ width: `${Math.round(star.brightness * 100)}%` }} />
            </div>
          )}

          {gone && (
            <p className="notice" role="status">
              별똥별이 되어 떨어졌어요.
              {(shown?.planets ?? 0) > 0 && " 이어진 이야기도 함께 사라졌어요."}
            </p>
          )}

          {!gone && (
            <div className="actions">
              <button
                className="primary"
                onClick={recommend}
                disabled={busy !== null || blinded || (!permanent && left <= 0)}
              >
                {busy === "recommend" ? "공감하는 중…" : "공감하기"}
              </button>
              <button onClick={share} disabled={busy !== null}>
                링크 공유
              </button>
              <button className="quiet" onClick={report} disabled={busy !== null || blinded}>
                {busy === "report" ? "신고하는 중…" : "신고"}
              </button>
            </div>
          )}

          {notice && !gone && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}

          {(permanent || left > 0 || blinded) && (
            <StoriesSection
              key={`stories:${star.id}`}
              star={shown ?? star}
              minPlanets={minPlanets}
              onStarChange={patchStar}
              onSupport={(n) => onSupport?.(n)}
            />
          )}

          {/* 아래에 붙는 칸(행성계 잇기 등)은 따로 감싸서, 그 key가 이야기 칸의 key와
              겹쳐도 React가 이야기 칸을 거듭 붙이지 않게 합니다. */}
          {children && <div className="panel-extra">{children}</div>}
        </>
      )}
    </aside>
  );
}
