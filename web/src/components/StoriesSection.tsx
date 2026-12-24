"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { planetCount } from "@/lib/cosmos";
import type { LiveStar, Reply, Star, SupportNotice } from "@/lib/types";

const MAX_LENGTH = 200;

interface Props {
  star: LiveStar;
  /** 행성계가 되는 이야기 수 */
  minPlanets: number;
  /** 이야기를 써서 부모 별이 바뀌었을 때 (이야기 수·수명·밝기) */
  onStarChange(changes: Partial<Star>): void;
  onSupport(notice: SupportNotice): void;
}

/**
 * 별에 이어 쓰는 이야기(행성).
 * 이야기는 부모 별과 함께 살고 함께 사라져요. 이야기가 모이면 별이 행성계가 됩니다.
 */
export default function StoriesSection({ star, minPlanets, onStarChange, onSupport }: Props) {
  const [replies, setReplies] = useState<Reply[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const loadedFor = useRef(-1);

  const load = useCallback(async () => {
    try {
      const list = await getApi().listReplies(star.id);
      setReplies(list.replies);
      setLoadError(null);
      loadedFor.current = list.total;
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "이야기를 불러오지 못했어요.");
    }
  }, [star.id]);

  const planets = planetCount(star);
  // 처음 열 때, 그리고 다른 사람이 이야기를 이어 써서 이야기 수가 바뀌면 다시 불러옵니다.
  useEffect(() => {
    if (loadedFor.current === planets) return;
    const timer = setTimeout(load, 0);
    return () => clearTimeout(timer);
  }, [load, planets]);

  const blinded = star.status === "blinded";
  const length = Array.from(text.trim()).length;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (length === 0 || length > MAX_LENGTH) return;
    setBusy("write");
    setNotice(null);
    try {
      const created = await getApi().createReply(star.id, text.trim());
      setReplies((prev) => [...(prev ?? []), created.reply]);
      loadedFor.current = created.star.planets;
      setText("");
      onStarChange({
        planets: created.star.planets,
        score: created.star.score,
        brightness: created.star.brightness,
        status: created.star.status,
        ...(created.star.status === "active"
          ? { ttl_seconds: created.star.ttl_seconds, expires_at: created.star.expires_at }
          : {}),
      });
      setNotice(
        created.became_system
          ? "이야기가 모여 이 별이 행성계가 되었어요!"
          : "이야기를 이었어요. 별이 조금 더 오래 빛나요.",
      );
      if (created.support) onSupport(created.support);
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : "이야기를 잇지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  async function react(reply: Reply, kind: "recommend" | "report") {
    if (kind === "report" && !window.confirm("이 이야기를 신고할까요? 신고가 많이 모이면 가려져요.")) {
      return;
    }
    setBusy(`${kind}:${reply.id}`);
    setNotice(null);
    try {
      const api = getApi();
      const r =
        kind === "recommend"
          ? await api.recommendReply(star.id, reply.id)
          : await api.reportReply(star.id, reply.id);
      setReplies((prev) =>
        (prev ?? []).map((x) =>
          x.id === reply.id
            ? {
                ...x,
                recommendations: r.recommendations,
                reports: r.reports,
                status: r.status,
                content: r.status === "blinded" ? "" : x.content,
              }
            : x,
        ),
      );
      setNotice(r.message ?? (kind === "recommend" ? "이야기에 공감했어요." : "신고했어요."));
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : "반영하지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  const count = replies?.length ?? planets;
  const left = Math.max(0, minPlanets - count);

  return (
    <section className="stories" aria-label="이어 쓴 이야기">
      <h2 className="stories-title">
        이야기 <span className="muted">{count}개</span>
      </h2>
      <p className="muted stories-hint">
        {count >= minPlanets
          ? "이야기가 모여 행성계가 되었어요. 이야기는 이 별과 함께 살고 함께 사라져요."
          : `이야기가 ${left}개 더 모이면 행성계가 돼요. 이야기는 이 별과 함께 살고 함께 사라져요.`}
      </p>

      {loadError && !replies && <p className="muted">{loadError}</p>}

      {replies && replies.length > 0 && (
        <ol className="story-list">
          {replies.map((reply) => (
            <li key={reply.id} className={reply.status === "blinded" ? "story blinded" : "story"}>
              <p>{reply.status === "blinded" ? "신고가 많이 모여 가려진 이야기예요." : reply.content}</p>
              <div className="story-actions">
                <button
                  className="quiet"
                  onClick={() => react(reply, "recommend")}
                  disabled={busy !== null || reply.status === "blinded"}
                  aria-label={`이야기에 공감하기, 지금 ${reply.recommendations}명`}
                >
                  공감 {reply.recommendations}
                </button>
                <button
                  className="quiet"
                  onClick={() => react(reply, "report")}
                  disabled={busy !== null || reply.status === "blinded"}
                >
                  신고
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}

      {!blinded && (
        <form className="story-form" onSubmit={submit}>
          <label className="sr-only" htmlFor={`story-${star.id}`}>
            이 별에 이야기 잇기
          </label>
          <textarea
            id={`story-${star.id}`}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="이 별에 이어지는 이야기를 남겨 보세요"
            rows={2}
            maxLength={MAX_LENGTH * 2}
          />
          <div className="story-form-row">
            <span className={length > MAX_LENGTH ? "count over" : "count muted"}>
              {length}/{MAX_LENGTH}
            </span>
            <button
              type="submit"
              className="primary"
              disabled={busy !== null || length === 0 || length > MAX_LENGTH}
            >
              {busy === "write" ? "잇는 중…" : "이야기 잇기"}
            </button>
          </div>
        </form>
      )}

      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
    </section>
  );
}
