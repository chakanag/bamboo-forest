"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import type { CreatedStar } from "@/lib/types";

const MAX_LENGTH = 200;

interface Props {
  onClose(): void;
  onCreated(star: CreatedStar): void;
}

/** 새 별 띄우기. 익명 토큰이 없으면 이때 먼저 받습니다. */
export default function Composer({ onClose, onCreated }: Props) {
  const [content, setContent] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    areaRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const trimmed = content.trim();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!trimmed || sending) return;
    setSending(true);
    setError(null);
    try {
      const star = await getApi().createStar(trimmed);
      onCreated(star);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429 && err.retryAfter) {
        setError(`별을 너무 자주 띄웠어요. ${err.retryAfter}초 뒤에 다시 해 주세요.`);
      } else {
        setError(err instanceof ApiError ? err.message : "별을 띄우지 못했어요.");
      }
      setSending(false);
    }
  }

  return (
    <div className="overlay" onClick={onClose}>
      <form
        className="composer"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="composer-title"
      >
        <h2 id="composer-title">별 띄우기</h2>
        <p className="muted">
          아무도 보지 않으면 10분 뒤에 사라져요. 공감을 많이 받으면 영원히 남아요.
        </p>
        <textarea
          ref={areaRef}
          value={content}
          onChange={(e) => setContent(e.target.value.slice(0, MAX_LENGTH))}
          placeholder="지금 떠오른 생각을 적어 보세요"
          rows={5}
          maxLength={MAX_LENGTH}
          aria-label="별에 담을 글"
        />
        <div className="composer-foot">
          <span className="muted">
            {content.length}/{MAX_LENGTH}
          </span>
          <div className="actions">
            <button type="button" onClick={onClose} disabled={sending}>
              취소
            </button>
            <button type="submit" className="primary" disabled={!trimmed || sending}>
              {sending ? "띄우는 중…" : "띄우기"}
            </button>
          </div>
        </div>
        {error && (
          <p className="notice error" role="alert">
            {error}
          </p>
        )}
      </form>
    </div>
  );
}
