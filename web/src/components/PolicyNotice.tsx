"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";

import { POLICY_CHANGE } from "@/lib/legal";

const never = () => () => {};

/** 약관·처리방침이 바뀐 것을 알립니다. noticeUntil이 지나면 저절로 사라집니다. */
export default function PolicyNotice() {
  const recent = useSyncExternalStore(
    never,
    () => Date.now() < Date.parse(POLICY_CHANGE.noticeUntil),
    () => false,
  );
  if (!recent) return null;
  return (
    <p className="policy-notice">
      {POLICY_CHANGE.date}부터 <Link href="/terms">이용약관</Link>과 <Link href="/privacy">개인정보처리방침</Link>이
      바뀌었어요. {POLICY_CHANGE.summary}
    </p>
  );
}
