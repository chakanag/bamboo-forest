"use client";

import { type FormEvent, useEffect, useMemo, useState } from "react";

import {
  type AdminReply,
  type AdminSession,
  type AdminStar,
  type AuthorPause,
  type BlockedWord,
  type BlockedWordEvent,
  type PauseDays,
  createAdminClient,
  describeEvent,
  starRefFromInput,
} from "@/lib/admin";
import { API_URL, ApiError } from "@/lib/api";
import { APP_NAME } from "@/lib/site";
import BetaAdmin from "./BetaAdmin";

const PER_PAGE = 30;
type ActiveFilter = "all" | "on" | "off";

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.message : fallback;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" });
}

/** 관리자 화면: 로그인 → 베타(지표·초대 코드·의견), 별 지우기와 쓰기 멈춤, 금칙어 관리와 변경 이력 */
export default function AdminClient() {
  const [session, setSession] = useState<AdminSession | null>(null);
  const [checking, setChecking] = useState(true);

  const admin = useMemo(
    () =>
      createAdminClient({
        baseUrl: API_URL,
        storage: typeof window !== "undefined" ? window.sessionStorage : null,
        onSessionEnd: () => setSession(null),
      }),
    [],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      let current: AdminSession | null = null;
      if (admin.hasSession()) current = await admin.session().catch(() => null);
      if (cancelled) return;
      setSession(current);
      setChecking(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [admin]);

  if (checking) return <main className="admin"><p className="muted">확인하는 중…</p></main>;

  return (
    <main className="admin">
      <header className="admin-head">
        <h1>{APP_NAME} 관리자</h1>
        {session && (
          <div className="admin-who">
            <span className="muted">
              {session.name} · {formatTime(session.expires_at)}까지
            </span>
            <button
              className="quiet"
              onClick={() => {
                admin.logout();
                setSession(null);
              }}
            >
              로그아웃
            </button>
          </div>
        )}
      </header>
      {session ? (
        <>
          <BetaAdmin admin={admin} />
          <StarRemoval admin={admin} />
          <BlockedWords admin={admin} />
        </>
      ) : (
        <LoginForm onLogin={(password, name) => admin.login(password, name).then(setSession)} />
      )}
    </main>
  );
}

function LoginForm({ onLogin }: { onLogin(password: string, name: string): Promise<void> }) {
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onLogin(password, name.trim() || "관리자");
      setPassword("");
    } catch (err) {
      setError(message(err, "로그인하지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="admin-card admin-login" onSubmit={submit}>
      <h2>로그인</h2>
      <label>
        이름 <span className="muted">(변경 이력에 남아요)</span>
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={30} placeholder="관리자" />
      </label>
      <label>
        관리자 비밀번호
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
        />
      </label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <button className="primary" type="submit" disabled={busy || !password}>
        {busy ? "확인 중…" : "로그인"}
      </button>
    </form>
  );
}

type Admin = ReturnType<typeof createAdminClient>;

function BlockedWords({ admin }: { admin: Admin }) {
  const [words, setWords] = useState<BlockedWord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [filter, setFilter] = useState<ActiveFilter>("all");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [historyFor, setHistoryFor] = useState<BlockedWord | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await admin.listWords({
          q: appliedQuery,
          active: filter === "all" ? null : filter === "on",
          page,
          perPage: PER_PAGE,
        });
        if (cancelled) return;
        setWords(res.words);
        setTotal(res.total);
        setError(null);
      } catch (e) {
        if (!cancelled) setError(message(e, "금칙어를 불러오지 못했어요."));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [admin, appliedQuery, filter, page, version]);

  /** 바꾼 뒤 목록과 이력을 다시 읽습니다. */
  function changed(text: string) {
    setNotice(text);
    setVersion((v) => v + 1);
  }

  const pages = Math.max(1, Math.ceil(total / PER_PAGE));

  return (
    <div className="admin-grid">
      <section className="admin-card">
        <h2>금칙어</h2>
        <p className="muted admin-help">
          글에 이 표현이 들어 있으면 별을 띄울 수 없어요. 띄어쓰기·기호·대소문자는 무시하고 비교해서
          &quot;나 쁜.말&quot;도 &quot;나쁜말&quot;로 걸려요. 바꾸면 다음 글부터 바로 적용돼요.
        </p>

        <AddWordForm
          onAdd={async (word, note) => {
            const created = await admin.createWord(word, note);
            changed(`"${created.word}"을(를) 추가했어요.`);
          }}
        />

        <form
          className="admin-toolbar"
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            setAppliedQuery(query);
          }}
        >
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="표현으로 찾기"
            aria-label="표현으로 찾기"
          />
          <select
            value={filter}
            onChange={(e) => {
              setPage(1);
              setFilter(e.target.value as ActiveFilter);
            }}
            aria-label="켜짐/꺼짐"
          >
            <option value="all">전체</option>
            <option value="on">켜짐</option>
            <option value="off">꺼짐</option>
          </select>
          <button type="submit">찾기</button>
        </form>

        {notice && <p className="notice" role="status">{notice}</p>}
        {error && <p className="notice error" role="alert">{error}</p>}

        {words.length === 0 ? (
          <p className="muted list-empty">
            {appliedQuery || filter !== "all" ? "찾는 금칙어가 없어요." : "아직 금칙어가 없어요."}
          </p>
        ) : (
          <ul className="admin-words">
            {words.map((w) => (
              <WordRow
                key={w.id}
                word={w}
                onSave={async (changes) => {
                  const updated = await admin.updateWord(w.id, changes);
                  changed(`"${updated.word}"을(를) 바꿨어요.`);
                }}
                onDelete={async () => {
                  await admin.deleteWord(w.id);
                  if (historyFor?.id === w.id) setHistoryFor(null);
                  changed(`"${w.word}"을(를) 지웠어요. 이력은 남아 있어요.`);
                }}
                onHistory={() => setHistoryFor(w)}
              />
            ))}
          </ul>
        )}

        <div className="admin-pager">
          <span className="muted">
            {total}개 · {page}/{pages}쪽
          </span>
          <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            이전
          </button>
          <button disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
            다음
          </button>
        </div>
      </section>

      <History
        key={`${historyFor?.id ?? "all"}-${version}`}
        admin={admin}
        word={historyFor}
        onShowAll={() => setHistoryFor(null)}
      />
    </div>
  );
}

const STATUS_LABEL: Record<string, string> = {
  active: "살아 있음",
  blinded: "블라인드됨",
  permanent: "영원히 남는 별",
};

const STAR_PER_PAGE = 20;
type StarPlace = "live" | "permanent";

/**
 * 별 지우기: 최근 별·신고된 별 목록에서 고르거나, 본문 글자·공유 링크로 찾아 지웁니다.
 * (개인정보 노출, 권리 침해 신고 등 신고 수를 기다릴 수 없을 때)
 */
function StarRemoval({ admin }: { admin: Admin }) {
  const [where, setWhere] = useState<StarPlace>("live");
  const [reported, setReported] = useState(false);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [stars, setStars] = useState<AdminStar[]>([]);
  const [total, setTotal] = useState(0);
  const [version, setVersion] = useState(0);
  const [storiesOf, setStoriesOf] = useState<string | null>(null);
  const [pauseVersion, setPauseVersion] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // 마지막으로 다 불러온 조건. 지금 조건과 다르면 불러오는 중입니다.
  const loadKey = JSON.stringify([where, reported, query, page, version]);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const loading = loadedKey !== loadKey;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const ref = starRefFromInput(query);
        const result = ref
          ? { stars: [await admin.getStar(ref)], total: 1 }
          : await admin.listStars({ where, q: query, reported, page, perPage: STAR_PER_PAGE });
        if (cancelled) return;
        setStars(result.stars);
        setTotal(result.total);
        setError(null);
      } catch (err) {
        if (cancelled) return;
        setStars([]);
        setTotal(0);
        setError(message(err, "별을 불러오지 못했어요."));
      }
      if (!cancelled) setLoadedKey(loadKey);
    })();
    return () => {
      cancelled = true;
    };
  }, [admin, where, reported, query, page, version, loadKey]);

  async function remove(star: AdminStar) {
    const preview = star.content.length > 40 ? `${star.content.slice(0, 40)}…` : star.content;
    const ok = window.confirm(
      `"${preview || "(본문 없음)"}" 별을 본문과 반응 기록까지 지울까요? 되돌릴 수 없어요.`,
    );
    if (!ok) return;
    setBusyId(star.id);
    setError(null);
    setNotice(null);
    try {
      await admin.deleteStar(star.id);
      setNotice("별을 지웠어요.");
      setVersion((v) => v + 1);
    } catch (err) {
      setError(message(err, "지우지 못했어요."));
    } finally {
      setBusyId(null);
    }
  }

  function paused(made: AuthorPause) {
    setError(null);
    setNotice(`이 글을 쓴 사람은 ${formatTime(made.until)}까지 새 글을 쓸 수 없어요. 글은 그대로 있어요.`);
    setPauseVersion((v) => v + 1);
  }

  const pages = Math.max(1, Math.ceil(total / STAR_PER_PAGE));
  const searchingById = starRefFromInput(query) !== null;

  return (
    <section className="admin-card">
      <h2>별 지우기·쓰기 멈춤</h2>
      <p className="muted admin-help">
        개인정보가 담긴 글이나 권리 침해·불법 정보 신고처럼 신고 수를 기다릴 수 없을 때 써요.
        목록에서 고르거나, 글에 들어 있는 말이나 별 공유 링크로 찾을 수 있어요. 지우면 본문과
        반응 기록까지 사라져요. &quot;쓰기 멈춤&quot;은 별을 그대로 두고, 쓴 사람이 정한 날까지 새 별과
        이야기를 쓰지 못하게 해요.
      </p>

      <div className="admin-toolbar" role="group" aria-label="어느 별을 볼지">
        <button
          className={where === "live" ? "primary" : undefined}
          aria-pressed={where === "live"}
          onClick={() => {
            setWhere("live");
            setPage(1);
          }}
        >
          살아 있는 별
        </button>
        <button
          className={where === "permanent" ? "primary" : undefined}
          aria-pressed={where === "permanent"}
          onClick={() => {
            setWhere("permanent");
            setPage(1);
          }}
        >
          영원히 남는 별
        </button>
        <label>
          <input
            type="checkbox"
            checked={reported}
            onChange={(e) => {
              setReported(e.target.checked);
              setPage(1);
            }}
          />{" "}
          신고된 별만
        </label>
      </div>

      <form
        className="admin-toolbar"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          setNotice(null);
          setPage(1);
          setQuery(input.trim());
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="글에 들어 있는 말 또는 별 공유 링크"
          aria-label="글에 들어 있는 말 또는 별 공유 링크"
          maxLength={300}
        />
        <button type="submit">찾기</button>
        {query && (
          <button
            type="button"
            className="quiet"
            onClick={() => {
              setInput("");
              setQuery("");
              setPage(1);
            }}
          >
            지우고 전체 보기
          </button>
        )}
      </form>

      {error && <p className="notice error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {loading ? (
        <p className="muted">불러오는 중…</p>
      ) : stars.length === 0 ? (
        !error && <p className="muted">조건에 맞는 별이 없어요.</p>
      ) : (
        <ul className="admin-words admin-star-list">
          {stars.map((star) => (
            <li key={star.id}>
              <p className="admin-star-content">{star.content || "(본문 없음)"}</p>
              <p className="muted admin-meta">
                {STATUS_LABEL[star.status] ?? star.status} · {formatTime(star.created_at)} · 공감{" "}
                {star.recommendations} · 신고 {star.reports}
              </p>
              <div className="admin-row-actions">
                <button
                  onClick={() => setStoriesOf(storiesOf === star.id ? null : star.id)}
                  aria-expanded={storiesOf === star.id}
                >
                  이야기 보기
                </button>
                <button
                  className="danger"
                  onClick={() => remove(star)}
                  disabled={busyId !== null}
                >
                  {busyId === star.id ? "지우는 중…" : "지우기"}
                </button>
              </div>
              <PauseAuthor
                onPause={(days, note) => admin.pauseAuthor(star.id, days, note).then(paused)}
              />
              {storiesOf === star.id && (
                <StarStories
                  admin={admin}
                  starId={star.id}
                  onPaused={paused}
                />
              )}
            </li>
          ))}
        </ul>
      )}

      {!searchingById && total > STAR_PER_PAGE && (
        <div className="admin-pager">
          <span className="muted">
            {total}개 · {page}/{pages}쪽
          </span>
          <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            이전
          </button>
          <button disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
            다음
          </button>
        </div>
      )}
      {where === "live" && !searchingById && (
        <p className="muted admin-help">살아 있는 별은 최근 1,000개 안에서 찾아요.</p>
      )}
      <Pauses admin={admin} version={pauseVersion} />
    </section>
  );
}

/** 이 글을 쓴 사람의 쓰기 멈춤: 누르면 기간과 메모를 묻습니다. */
function PauseAuthor({ onPause }: { onPause(days: PauseDays, note: string): Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState<PauseDays>(7);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onPause(days, note.trim());
      setOpen(false);
      setNote("");
    } catch (err) {
      setError(message(err, "쓰기를 멈추지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  if (!open) return <button onClick={() => setOpen(true)}>쓰기 멈춤</button>;
  return (
    <form className="admin-toolbar" onSubmit={submit}>
      <select
        value={days}
        onChange={(e) => setDays(Number(e.target.value) as PauseDays)}
        aria-label="멈출 기간"
      >
        <option value={1}>1일</option>
        <option value={7}>7일</option>
        <option value={30}>30일</option>
      </select>
      <input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="이유 메모 (개인정보는 적지 마세요)"
        aria-label="이유 메모"
        maxLength={200}
      />
      <button className="primary" type="submit" disabled={busy}>
        {busy ? "멈추는 중…" : "멈추기"}
      </button>
      <button type="button" className="quiet" onClick={() => setOpen(false)}>
        취소
      </button>
      {error && <p className="notice error" role="alert">{error}</p>}
    </form>
  );
}

/** 별에 이어 쓴 이야기 목록. 이야기를 쓴 사람의 쓰기도 멈출 수 있습니다. */
function StarStories({
  admin,
  starId,
  onPaused,
}: {
  admin: Admin;
  starId: string;
  onPaused(made: AuthorPause): void;
}) {
  const [stories, setStories] = useState<AdminReply[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    admin
      .listStories(starId)
      .then((list) => {
        if (!cancelled) setStories(list);
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "이야기를 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, starId]);

  if (error) return <p className="notice error" role="alert">{error}</p>;
  if (stories === null) return <p className="muted">불러오는 중…</p>;
  if (stories.length === 0) return <p className="muted">이어 쓴 이야기가 없어요.</p>;
  return (
    <ul className="admin-words">
      {stories.map((story) => (
        <li key={story.id}>
          <p className="admin-star-content">{story.content}</p>
          <p className="muted admin-meta">
            {STATUS_LABEL[story.status] ?? story.status} · {formatTime(story.created_at)} · 신고{" "}
            {story.reports}
          </p>
          <PauseAuthor
            onPause={(days, note) =>
              admin.pauseStoryAuthor(starId, story.id, days, note).then(onPaused)
            }
          />
        </li>
      ))}
    </ul>
  );
}

/** 걸려 있는 쓰기 멈춤 목록. 누구인지는 보이지 않고, 메모와 기한으로 알아봅니다. */
function Pauses({ admin, version }: { admin: Admin; version: number }) {
  const [pauses, setPauses] = useState<AuthorPause[]>([]);
  const [lifted, setLifted] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    admin
      .listPauses()
      .then((list) => {
        if (cancelled) return;
        setPauses(list);
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "쓰기 멈춤 목록을 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, version, lifted]);

  if (pauses.length === 0 && !error) return null;
  return (
    <>
      <h3>걸려 있는 쓰기 멈춤</h3>
      {error && <p className="notice error" role="alert">{error}</p>}
      <ul className="admin-words">
        {pauses.map((p) => (
          <li key={p.id}>
            <p>{p.note || "(메모 없음)"}</p>
            <p className="muted admin-meta">
              {formatTime(p.until)}까지 · {p.by} · {formatTime(p.created_at)}에 멈춤
            </p>
            <div className="admin-row-actions">
              <button
                onClick={() =>
                  admin
                    .liftPause(p.id)
                    .then(() => setLifted((v) => v + 1))
                    .catch((e) => setError(message(e, "풀지 못했어요.")))
                }
              >
                풀기
              </button>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

function AddWordForm({ onAdd }: { onAdd(word: string, note: string): Promise<void> }) {
  const [word, setWord] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onAdd(word, note);
      setWord("");
      setNote("");
    } catch (err) {
      setError(message(err, "추가하지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="admin-add" onSubmit={submit}>
      <input
        value={word}
        onChange={(e) => setWord(e.target.value)}
        placeholder="막을 표현 (두 글자 이상)"
        aria-label="막을 표현"
        maxLength={100}
        required
      />
      <input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="메모 (선택)"
        aria-label="메모"
        maxLength={200}
      />
      <button className="primary" type="submit" disabled={busy || !word.trim()}>
        추가
      </button>
      {error && <p className="notice error admin-add-error" role="alert">{error}</p>}
    </form>
  );
}

interface RowProps {
  word: BlockedWord;
  onSave(changes: { word?: string; note?: string; active?: boolean }): Promise<void>;
  onDelete(): Promise<void>;
  onHistory(): void;
}

function WordRow({ word, onSave, onDelete, onHistory }: RowProps) {
  const [editing, setEditing] = useState(false);
  const [draftWord, setDraftWord] = useState(word.word);
  const [draftNote, setDraftNote] = useState(word.note);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (e) {
      setError(message(e, "처리하지 못했어요."));
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className={word.active ? "" : "inactive"}>
      {editing ? (
        <form
          className="admin-edit"
          onSubmit={async (e) => {
            e.preventDefault();
            const changes: { word?: string; note?: string } = {};
            if (draftWord.trim() !== word.word) changes.word = draftWord;
            if (draftNote.trim() !== word.note) changes.note = draftNote;
            if (await run(() => onSave(changes))) setEditing(false);
          }}
        >
          <input value={draftWord} onChange={(e) => setDraftWord(e.target.value)} aria-label="표현" maxLength={100} />
          <input value={draftNote} onChange={(e) => setDraftNote(e.target.value)} aria-label="메모" maxLength={200} />
          <button className="primary" type="submit" disabled={busy || !draftWord.trim()}>
            저장
          </button>
          <button
            type="button"
            className="quiet"
            onClick={() => {
              setEditing(false);
              setDraftWord(word.word);
              setDraftNote(word.note);
              setError(null);
            }}
          >
            취소
          </button>
        </form>
      ) : (
        <div className="admin-word">
          <div>
            <strong>{word.word}</strong>
            {word.normalized !== word.word && <span className="muted"> → {word.normalized}</span>}
            {!word.active && <span className="admin-badge">꺼짐</span>}
            {word.note && <p className="muted admin-note">{word.note}</p>}
            <p className="muted admin-meta">
              {word.updated_by} · {formatTime(word.updated_at)}
            </p>
          </div>
          <div className="admin-row-actions">
            <button disabled={busy} onClick={() => run(() => onSave({ active: !word.active }))}>
              {word.active ? "끄기" : "켜기"}
            </button>
            <button disabled={busy} onClick={() => setEditing(true)}>
              수정
            </button>
            <button className="quiet" onClick={onHistory}>
              이력
            </button>
            <button
              className="danger"
              disabled={busy}
              onClick={() => {
                if (window.confirm(`"${word.word}"을(를) 지울까요? 변경 이력은 남아요.`)) run(onDelete);
              }}
            >
              삭제
            </button>
          </div>
        </div>
      )}
      {error && <p className="notice error" role="alert">{error}</p>}
    </li>
  );
}

function History({
  admin,
  word,
  onShowAll,
}: {
  admin: Admin;
  word: BlockedWord | null;
  onShowAll(): void;
}) {
  const [events, setEvents] = useState<BlockedWordEvent[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    admin
      .history({ wordId: word?.id ?? null, perPage: 30 })
      .then((res) => {
        if (!cancelled) setEvents(res.events);
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "이력을 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, word]);

  return (
    <section className="admin-card admin-history">
      <h2>{word ? `"${word.word}" 이력` : "최근 변경 이력"}</h2>
      {word && (
        <button className="quiet" onClick={onShowAll}>
          전체 이력 보기
        </button>
      )}
      {error && <p className="notice error" role="alert">{error}</p>}
      {events.length === 0 ? (
        <p className="muted">아직 바뀐 것이 없어요.</p>
      ) : (
        <ol>
          {events.map((e) => (
            <li key={e.id}>
              <span>{describeEvent(e)}</span>
              <span className="muted admin-meta">
                {e.actor} · {formatTime(e.created_at)}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
