"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import type { FeedbackKind } from "@/lib/types";

const MAX_LENGTH = 1000;

const KINDS: { value: FeedbackKind; label: string }[] = [
  { value: "bug", label: "버그·오류" },
  { value: "idea", label: "제안" },
  { value: "other", label: "기타" },
];

interface Props {
  onClose(): void;
}

/** 의견 보내기 (버그 신고·제안). 누가 보냈는지는 남지 않습니다. */
export default function FeedbackDialog({ onClose }: Props) {
  const [kind, setKind] = useState<FeedbackKind>("bug");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    areaRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const trimmed = message.trim();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!trimmed || sending) return;
    setSending(true);
    setError(null);
    try {
      const res = await getApi().sendFeedback(kind, trimmed, window.location.pathname);
      setDone(res.message);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setError("의견을 너무 자주 보냈어요. 조금 뒤에 다시 보내 주세요.");
      } else {
        setError(err instanceof ApiError ? err.message : "의견을 보내지 못했어요.");
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="overlay" onClick={onClose}>
      <form
        className="composer feedback-dialog"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="feedback-title"
      >
        <h2 id="feedback-title">의견 보내기</h2>
        {done ? (
          <>
            <p role="status">{done}</p>
            <div className="actions">
              <button type="button" className="primary" onClick={onClose}>
                닫기
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="muted">
              불편한 점, 고장 난 곳, 바라는 기능을 알려 주세요. 누가 보냈는지는 남지 않아요. 이름이나
              연락처는 적지 말아 주세요.
            </p>
            <div className="feedback-kinds" role="radiogroup" aria-label="의견 종류">
              {KINDS.map((k) => (
                <label key={k.value} className={kind === k.value ? "chip selected" : "chip"}>
                  <input
                    type="radio"
                    name="feedback-kind"
                    value={k.value}
                    checked={kind === k.value}
                    onChange={() => setKind(k.value)}
                  />
                  {k.label}
                </label>
              ))}
            </div>
            <textarea
              ref={areaRef}
              value={message}
              onChange={(e) => setMessage(e.target.value.slice(0, MAX_LENGTH))}
              placeholder={kind === "bug" ? "무엇을 하다가 어떤 일이 생겼나요?" : "자유롭게 적어 주세요"}
              rows={5}
              maxLength={MAX_LENGTH}
              aria-label="의견 내용"
            />
            <div className="composer-foot">
              <span className="muted">
                {message.length}/{MAX_LENGTH}
              </span>
              <div className="actions">
                <button type="button" onClick={onClose} disabled={sending}>
                  취소
                </button>
                <button type="submit" className="primary" disabled={!trimmed || sending}>
                  {sending ? "보내는 중…" : "보내기"}
                </button>
              </div>
            </div>
          </>
        )}
        {error && (
          <p className="notice error" role="alert">
            {error}
          </p>
        )}
      </form>
    </div>
  );
}
