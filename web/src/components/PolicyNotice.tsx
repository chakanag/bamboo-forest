"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";

import { NEXT_POLICY_CHANGE, POLICY_CHANGE } from "@/lib/legal";

const never = () => () => {};

/** 약관·처리방침이 바뀐 것과 곧 바뀌는 것을 알립니다. 때가 지나면 저절로 사라집니다. */
export default function PolicyNotice() {
  const recent = useSyncExternalStore(
    never,
    () => Date.now() < Date.parse(POLICY_CHANGE.noticeUntil),
    () => false,
  );
  const upcoming = useSyncExternalStore(
    never,
    () => Date.now() < Date.parse(NEXT_POLICY_CHANGE.startsAt),
    () => false,
  );
  if (upcoming) {
    return (
      <p className="policy-notice">
        {NEXT_POLICY_CHANGE.date}부터 <Link href="/terms">이용약관</Link>과{" "}
        <Link href="/privacy">개인정보처리방침</Link>이 바뀌어요. {NEXT_POLICY_CHANGE.summary}
      </p>
    );
  }
  if (!recent) return null;
  return (
    <p className="policy-notice">
      {POLICY_CHANGE.date}부터 <Link href="/terms">이용약관</Link>과 <Link href="/privacy">개인정보처리방침</Link>이
      바뀌었어요. {POLICY_CHANGE.summary}
    </p>
  );
}
