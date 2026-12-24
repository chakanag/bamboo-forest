"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { planetCount } from "@/lib/cosmos";
import { excerpt } from "@/lib/stars";
import type { LinkItem, LinkSuggestion } from "@/lib/types";

interface Props {
  starId: string;
  /** 이 별의 이야기 수 (바뀌면 별지기인지 다시 확인합니다) */
  planets: number;
  onSelect(id: string): void;
  /** 선이 이어지거나 끊겼을 때 (우주 지도 다시 불러오기) */
  onCosmosChanged(): void;
}

/**
 * 행성계 잇기 (서로 허락)
 *
 * 별지기(별을 띄운 사람, 공감을 가장 많이 받은 이야기를 쓴 사람)가 다른 행성계에 잇기를
 * 요청하고, 그쪽 별지기가 받아들이면 선이 생겨요. 이어진 행성계가 모이면 은하가 됩니다.
 */
export default function LinksSection({ starId, planets, onSelect, onCosmosChanged }: Props) {
  const [links, setLinks] = useState<LinkItem[]>([]);
  const [keeper, setKeeper] = useState(false);
  const [suggestions, setSuggestions] = useState<LinkSuggestion[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    const api = getApi();
    // 별지기인지는 익명 토큰으로만 알 수 있어요.
    await api.ensureToken().catch(() => null);
    try {
      const list = await api.listLinks(starId);
      setLinks(list.links);
      setKeeper(list.is_keeper);
    } catch {
      // 선 목록을 못 불러와도 별과 이야기는 그대로 보여 줍니다.
    }
  }, [starId]);

  useEffect(() => {
    const timer = setTimeout(load, 0);
    return () => clearTimeout(timer);
  }, [load, planets]);

  async function act(key: string, run: () => Promise<string | null>) {
    setBusy(key);
    setNotice(null);
    try {
      const message = await run();
      setNotice(message);
      await load();
      onCosmosChanged();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "반영하지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  async function showSuggestions() {
    setBusy("suggest");
    setNotice(null);
    try {
      const found = await getApi().linkSuggestions(starId);
      setSuggestions(found.suggestions);
      if (found.suggestions.length === 0) setNotice("지금은 이어 볼 만한 다른 행성계가 없어요.");
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "추천을 불러오지 못했어요.");
    } finally {
      setBusy(null);
    }
  }

  const linked = links.filter((l) => l.state === "linked");
  const incoming = links.filter((l) => l.state === "incoming");
  const outgoing = links.filter((l) => l.state === "outgoing");
  const api = getApi();

  return (
    <section className="links" aria-label="행성계 잇기">
      <h2 className="stories-title">
        이어진 행성계 <span className="muted">{linked.length}개</span>
      </h2>

      {linked.length > 0 && (
        <ul className="link-list">
          {linked.map((l) => (
            <li key={l.star.id}>
              <button className="link-name" onClick={() => onSelect(l.star.id)}>
                {excerpt(l.star.content, 30)}
              </button>
              {keeper && (
                <button
                  className="quiet"
                  disabled={busy !== null}
                  onClick={() =>
                    window.confirm("두 행성계 사이의 선을 끊을까요?") &&
                    act(`cut:${l.star.id}`, async () => {
                      await api.removeLink(starId, l.star.id);
                      return "선을 끊었어요.";
                    })
                  }
                >
                  끊기
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {!keeper && (
        <p className="muted stories-hint">
          별을 띄운 사람과 공감을 가장 많이 받은 이야기를 쓴 사람이 이 행성계의 별지기예요.
          별지기끼리 허락하면 행성계가 이어지고, 이어진 행성계가 모이면 은하가 돼요.
        </p>
      )}

      {keeper && incoming.length > 0 && (
        <>
          <h3 className="links-subtitle">받은 잇기 요청</h3>
          <ul className="link-list">
            {incoming.map((l) => (
              <li key={l.star.id}>
                <button className="link-name" onClick={() => onSelect(l.star.id)}>
                  {excerpt(l.star.content, 30)}
                </button>
                <button
                  className="primary"
                  disabled={busy !== null}
                  onClick={() =>
                    act(`accept:${l.star.id}`, async () => (await api.acceptLink(starId, l.star.id)).message)
                  }
                >
                  받아들이기
                </button>
                <button
                  className="quiet"
                  disabled={busy !== null}
                  onClick={() =>
                    act(`decline:${l.star.id}`, async () => {
                      await api.removeLink(starId, l.star.id);
                      return "요청을 거절했어요.";
                    })
                  }
                >
                  거절
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {keeper && outgoing.length > 0 && (
        <>
          <h3 className="links-subtitle">보낸 잇기 요청</h3>
          <ul className="link-list">
            {outgoing.map((l) => (
              <li key={l.star.id}>
                <button className="link-name" onClick={() => onSelect(l.star.id)}>
                  {excerpt(l.star.content, 30)}
                </button>
                <span className="muted">기다리는 중</span>
                <button
                  className="quiet"
                  disabled={busy !== null}
                  onClick={() =>
                    act(`cancel:${l.star.id}`, async () => {
                      await api.removeLink(starId, l.star.id);
                      return "요청을 취소했어요.";
                    })
                  }
                >
                  취소
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {keeper && (
        <>
          {suggestions === null ? (
            <button onClick={showSuggestions} disabled={busy !== null}>
              {busy === "suggest" ? "찾는 중…" : "비슷한 행성계 찾기"}
            </button>
          ) : (
            suggestions.length > 0 && (
              <>
                <h3 className="links-subtitle">이야기가 비슷한 행성계</h3>
                <ul className="link-list">
                  {suggestions.map((s) => (
                    <li key={s.star.id}>
                      <button className="link-name" onClick={() => onSelect(s.star.id)}>
                        {excerpt(s.star.content, 30)}
                        <span className="muted"> · 이야기 {planetCount(s.star)}개</span>
                      </button>
                      <button
                        disabled={busy !== null}
                        onClick={() =>
                          act(`request:${s.star.id}`, async () => {
                            const r = await api.requestLink(starId, s.star.id);
                            setSuggestions((prev) => (prev ?? []).filter((x) => x.star.id !== s.star.id));
                            return r.message;
                          })
                        }
                      >
                        잇기 요청
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )
          )}
        </>
      )}

      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
    </section>
  );
}
