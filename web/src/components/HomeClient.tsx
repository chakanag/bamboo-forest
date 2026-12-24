"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { getApi } from "@/lib/api";
import { galaxyIndex, galaxyLabel, isSystem } from "@/lib/cosmos";
import { APP_NAME, APP_NAME_KO, APP_TAGLINE } from "@/lib/site";
import type { CreatedStar, SupportNotice } from "@/lib/types";
import { useStars } from "@/lib/useStars";
import Composer from "./Composer";
import GalaxyPanel from "./GalaxyPanel";
import LinksSection from "./LinksSection";
import PolicyNotice from "./PolicyNotice";
import SiteFooter from "./SiteFooter";
import StarList from "./StarList";
import StarPanel from "./StarPanel";
import Universe from "./universe/Universe";

interface Props {
  /** 공유 링크(/star/[id])로 들어왔을 때 처음 열어 둘 별 */
  initialStarId?: string;
}

export default function HomeClient({ initialStarId }: Props) {
  const { stars, cosmos, error, loading, upsert, patch, refreshCosmos } = useStars();
  const [selectedId, setSelectedId] = useState<string | null>(initialStarId ?? null);
  const [galaxyId, setGalaxyId] = useState<string | null>(null);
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
    if (id === null) setGalaxyId(null);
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
  const minPlanets = cosmos.system_min_planets;
  const systems = stars.filter((s) => isSystem(s, minPlanets)).length;

  // 단계: 우주 → 은하 → 행성계. 고른 별이 은하에 속하면 그 은하도 함께 보여 줍니다.
  const galaxies = galaxyIndex(cosmos);
  const selected = selectedId ? stars.find((s) => s.id === selectedId) : undefined;
  const selectedGalaxy =
    (selectedId ? galaxies.get(selectedId) : undefined) ??
    (galaxyId ? cosmos.galaxies.find((g) => g.id === galaxyId) : undefined);
  const selectedIsSystem = !!selected && isSystem(selected, minPlanets);
  const zoomTarget = selectedIsSystem
    ? selectedId
    : selectedGalaxy && !selectedId
      ? `galaxy:${selectedGalaxy.id}`
      : null;

  const openGalaxy = useCallback(
    (id: string) => {
      setGalaxyId(id);
      setSelectedId(null);
      window.history.replaceState(null, "", "/");
    },
    [],
  );

  return (
    <main className={view === "list" ? "home as-list" : "home"}>
      <header className="topbar">
        <div>
          <h1>
            {APP_NAME} <span className="muted name-ko">{APP_NAME_KO}</span>
            {inviteOnly && <span className="beta-badge">베타</span>}
          </h1>
          <p className="muted tagline">
            {inviteOnly ? "지금은 초대받은 분만 별을 띄울 수 있어요. 둘러보기는 누구나 할 수 있어요." : APP_TAGLINE}
          </p>
          <PolicyNotice />
        </div>
        <div className="topbar-actions">
          <Link className="button" href="/constellation">
            별자리
          </Link>
          <Link className="button" href="/me">
            내 별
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
        {view === "universe" && (selectedGalaxy || selectedIsSystem) && (
          <nav className="breadcrumb" aria-label="우주 안의 위치">
            <button onClick={() => select(null)}>우주</button>
            {selectedGalaxy && (
              <>
                <span aria-hidden="true">›</span>
                <button
                  onClick={() => openGalaxy(selectedGalaxy.id)}
                  aria-current={!selectedId ? "page" : undefined}
                >
                  {galaxyLabel(selectedGalaxy, stars)}
                </button>
              </>
            )}
            {selectedIsSystem && (
              <>
                <span aria-hidden="true">›</span>
                <span aria-current="page">행성계</span>
              </>
            )}
          </nav>
        )}
      </header>

      {view === "universe" ? (
        <Universe
          stars={stars}
          cosmos={cosmos}
          selectedId={selectedId}
          focusId={initialStarId}
          zoomTarget={zoomTarget}
          onSelect={select}
          onSelectGalaxy={openGalaxy}
        />
      ) : (
        <StarList stars={stars} onSelect={select} />
      )}

      <footer className="status-bar muted" role="status">
        {error
          ? error
          : loading
            ? "별을 찾는 중…"
            : `떠 있는 별 ${alive}개 · 영원히 남은 별 ${permanent}개` +
              (systems > 0 ? ` · 행성계 ${systems}개` : "") +
              (cosmos.galaxies.length > 0 ? ` · 은하 ${cosmos.galaxies.length}개` : "")}
        <SiteFooter />
      </footer>

      {selectedId && (
        <StarPanel
          key={selectedId}
          starId={selectedId}
          initial={selected}
          minPlanets={minPlanets}
          galaxyName={selectedGalaxy ? galaxyLabel(selectedGalaxy, stars) : null}
          onClose={() => select(null)}
          onChange={upsert}
          onPatch={patch}
          onSupport={setSupport}
        >
          {selectedIsSystem && selected && (
            <LinksSection
              key={`links:${selected.id}`}
              starId={selected.id}
              planets={selected.planets ?? 0}
              onSelect={select}
              onCosmosChanged={refreshCosmos}
            />
          )}
        </StarPanel>
      )}

      {!selectedId && selectedGalaxy && (
        <GalaxyPanel
          galaxy={selectedGalaxy}
          stars={stars}
          onSelect={select}
          onClose={() => setGalaxyId(null)}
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
