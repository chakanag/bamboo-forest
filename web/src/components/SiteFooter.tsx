"use client";

import Link from "next/link";
import { useState } from "react";

import FeedbackDialog from "./FeedbackDialog";

/** 화면 아래 링크: 가입·로그인, 의견 보내기, 이용약관, 개인정보처리방침 */
export default function SiteFooter() {
  const [open, setOpen] = useState(false);
  return (
    <nav className="site-links" aria-label="서비스 정보">
      <Link href="/me">가입·로그인</Link>
      <span aria-hidden="true">·</span>
      <button type="button" className="link-button" onClick={() => setOpen(true)}>
        의견 보내기
      </button>
      <span aria-hidden="true">·</span>
      <Link href="/terms">이용약관</Link>
      <span aria-hidden="true">·</span>
      <Link href="/privacy">개인정보처리방침</Link>
      {open && <FeedbackDialog onClose={() => setOpen(false)} />}
    </nav>
  );
}
