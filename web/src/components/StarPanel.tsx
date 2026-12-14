"use client";

import { useEffect, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { starUrl } from "@/lib/site";
import { formatRemaining, remainingSeconds } from "@/lib/stars";
import type { LiveStar, Star } from "@/lib/types";
import { useNow } from "@/lib/useNow";

interface Props {
  starId: string;
  initial?: LiveStar;
  onClose(): void;
  onChange(star: Star): void;
}

/** 별 하나의 자세한 모습과 공감·신고·공유 */
export default function StarPanel({ starId, initial, onClose, onChange }: Props) {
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

  const left = star ? remainingSeconds(star, now) : 0;
  const permanent = star?.status === "permanent";
  const blinded = star?.status === "blinded";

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
            {permanent ? "영원히 남는 별" : blinded ? "가려진 별" : "떠 있는 별"}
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
              <dd>{permanent ? "영원히 남아요" : formatRemaining(left)}</dd>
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

          {notice && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}
        </>
      )}
    </aside>
  );
}
