"use client";

import { useCallback, useState } from "react";

import { APP_NAME, APP_TAGLINE } from "@/lib/site";
import type { Star } from "@/lib/types";
import { useStars } from "@/lib/useStars";
import Composer from "./Composer";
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

  const select = useCallback((id: string | null) => {
    setSelectedId(id);
    // 주소창도 별 링크로 바꿔서 그대로 공유할 수 있게 합니다.
    window.history.replaceState(null, "", id ? `/star/${encodeURIComponent(id)}` : "/");
  }, []);

  const onCreated = useCallback(
    (star: Star) => {
      upsert(star);
      setComposing(false);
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
          <h1>{APP_NAME}</h1>
          <p className="muted tagline">{APP_TAGLINE}</p>
        </div>
        <div className="topbar-actions">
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

      {composing && <Composer onClose={() => setComposing(false)} onCreated={onCreated} />}
    </main>
  );
}
