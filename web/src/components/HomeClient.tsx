"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { getApi } from "@/lib/api";
import { APP_NAME, APP_NAME_KO, APP_TAGLINE } from "@/lib/site";
import type { CreatedStar, SupportNotice } from "@/lib/types";
import { useStars } from "@/lib/useStars";
import Composer from "./Composer";
import SiteFooter from "./SiteFooter";
import StarList from "./StarList";
import StarPanel from "./StarPanel";
import Universe from "./universe/Universe";

interface Props {
  /** 공유 링크(/star/[id])로 들어왔을 때 처음 열어 둘 별 */
  initialStarId?: string;
}

export default function HomeClient({ initialStarId }: Props) {
  const { stars, error, loading, upsert } = useStars();
  const [selectedId, setSelectedId] = useState<string | null>(initialStarId ?? null);
  const [view, setView] = useState<"universe" | "list">("universe");
  const [composing, setComposing] = useState(false);
  const [support, setSupport] = useState<SupportNotice | null>(null);
  const [inviteOnly, setInviteOnly] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getApi()
      .beta()
      .then((info) => {
        if (!cancelled) setInviteOnly(info.invite_required);
      })
      .catch(() => {
        // 베타 설정을 못 읽어도 화면은 그대로 씁니다. 필요하면 별을 띄울 때 코드를 물어봐요.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const select = useCallback((id: string | null) => {
    setSelectedId(id);
    // 주소창도 별 링크로 바꿔서 그대로 공유할 수 있게 합니다.
    window.history.replaceState(null, "", id ? `/star/${encodeURIComponent(id)}` : "/");
  }, []);

  const onCreated = useCallback(
    ({ support: notice, ...star }: CreatedStar) => {
      upsert(star);
      setComposing(false);
      setSupport(notice);
      select(star.id);
    },
    [upsert, select],
  );

  const alive = stars.filter((s) => s.status !== "permanent").length;
  const permanent = stars.length - alive;

  return (
    <main className="home">
      <header className="topbar">
        <div>
          <h1>
            {APP_NAME} <span className="muted name-ko">{APP_NAME_KO}</span>
            {inviteOnly && <span className="beta-badge">베타</span>}
          </h1>
          <p className="muted tagline">
            {inviteOnly ? "지금은 초대받은 분만 별을 띄울 수 있어요. 둘러보기는 누구나 할 수 있어요." : APP_TAGLINE}
          </p>
        </div>
        <div className="topbar-actions">
          <Link className="button" href="/constellation">
            별자리
          </Link>
          <button
            onClick={() => setView(view === "universe" ? "list" : "universe")}
            aria-pressed={view === "list"}
          >
            {view === "universe" ? "목록으로 보기" : "우주로 보기"}
          </button>
          <button className="primary" onClick={() => setComposing(true)}>
            별 띄우기
          </button>
        </div>
      </header>

      {view === "universe" ? (
        <Universe stars={stars} selectedId={selectedId} focusId={initialStarId} onSelect={select} />
      ) : (
        <StarList stars={stars} onSelect={select} />
      )}

      <footer className="status-bar muted" role="status">
        {error
          ? error
          : loading
            ? "별을 찾는 중…"
            : `떠 있는 별 ${alive}개 · 영원히 남은 별 ${permanent}개`}
        <SiteFooter />
      </footer>

      {selectedId && (
        <StarPanel
          key={selectedId}
          starId={selectedId}
          initial={stars.find((s) => s.id === selectedId)}
          onClose={() => select(null)}
          onChange={upsert}
        />
      )}

      {support && (
        <aside className="support-notice" role="status" aria-live="polite">
          <p>{support.message}</p>
          <div className="actions">
            <a className="button primary" href={`tel:${support.phone}`}>
              {support.phone}에 전화하기
            </a>
            <button onClick={() => setSupport(null)}>닫기</button>
          </div>
        </aside>
      )}

      {composing && <Composer onClose={() => setComposing(false)} onCreated={onCreated} />}
    </main>
  );
}
