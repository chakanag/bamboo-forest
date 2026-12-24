"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";

import { POLICY_CHANGE } from "@/lib/legal";

const never = () => () => {};

/** 약관·처리방침이 바뀌기 전 알림. 시행일이 되면 저절로 사라집니다. */
export default function PolicyNotice() {
  const upcoming = useSyncExternalStore(
    never,
    () => Date.now() < Date.parse(POLICY_CHANGE.startsAt),
    () => false,
  );
  if (!upcoming) return null;
  return (
    <p className="policy-notice">
      {POLICY_CHANGE.date}부터 <Link href="/terms">이용약관</Link>과 <Link href="/privacy">개인정보처리방침</Link>이
      바뀌어요. {POLICY_CHANGE.summary}
    </p>
  );
}
