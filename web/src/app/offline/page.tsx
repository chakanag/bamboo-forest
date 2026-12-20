import type { Metadata } from "next";

import { APP_NAME } from "@/lib/site";

export const metadata: Metadata = {
  title: `연결 없음 · ${APP_NAME}`,
  robots: { index: false },
};

/** 인터넷이 끊겼을 때 서비스 워커가 보여 주는 화면 (미리 저장해 둡니다) */
export default function OfflinePage() {
  return (
    <main className="gone-star">
      <div className="gone-star-mark" aria-hidden="true" />
      <h1>인터넷 연결이 없어요</h1>
      <p className="muted">별은 실시간으로 태어나고 사라져서, 연결이 돌아오면 다시 보여 드릴게요.</p>
      <div className="actions">
        {/* 일반 링크로 페이지를 통째로 다시 받습니다: 연결이 돌아왔으면 바로 우주가 열립니다. */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="button primary" href="/">
          다시 시도
        </a>
      </div>
    </main>
  );
}
