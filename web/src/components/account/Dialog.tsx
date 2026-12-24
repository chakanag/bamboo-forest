"use client";

import { useEffect, useId, useRef } from "react";

interface Props {
  title: string;
  /** 없으면 바깥을 눌러도, Esc를 눌러도 닫히지 않습니다 (복구 코드를 저장하기 전 등) */
  onClose?: () => void;
  children: React.ReactNode;
}

/** 가입·로그인·확인에 함께 쓰는 창 */
export default function Dialog({ title, onClose, children }: Props) {
  const id = useId();
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    boxRef.current?.focus();
  }, [title]);

  useEffect(() => {
    if (!onClose) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="overlay" onClick={onClose}>
      <div
        ref={boxRef}
        className="composer account-dialog"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        tabIndex={-1}
      >
        <h2 id={id}>{title}</h2>
        {children}
      </div>
    </div>
  );
}
