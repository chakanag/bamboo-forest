"use client";

import { type FormEvent, useEffect, useMemo, useState } from "react";

import {
  type AdminSession,
  type AdminStar,
  type BlockedWord,
  type BlockedWordEvent,
  createAdminClient,
  describeEvent,
  starIdFromInput,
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

/** 관리자 화면: 로그인 → 베타(지표·초대 코드·의견), 별 지우기, 금칙어 관리와 변경 이력 */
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

/** 별 하나를 ID나 링크로 찾아 확인한 뒤 지웁니다 (개인정보 노출, 권리 침해 신고 등). */
function StarRemoval({ admin }: { admin: Admin }) {
  const [input, setInput] = useState("");
  const [star, setStar] = useState<AdminStar | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function find(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setStar(null);
    const id = starIdFromInput(input);
    if (!id) {
      setError("별 ID(post_…)나 별 공유 링크를 넣어 주세요.");
      return;
    }
    setBusy(true);
    try {
      setStar(await admin.getStar(id));
    } catch (err) {
      setError(message(err, "별을 불러오지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!star) return;
    const ok = window.confirm(
      "이 별을 본문과 반응 기록까지 지울까요? 되돌릴 수 없어요.",
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await admin.deleteStar(star.id);
      setNotice(`${star.id}을(를) 지웠어요.`);
      setStar(null);
      setInput("");
    } catch (err) {
      setError(message(err, "지우지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="admin-card admin-stars">
      <h2>별 지우기</h2>
      <p className="muted admin-help">
        개인정보가 담긴 글이나 권리 침해·불법 정보 신고처럼 신고 수를 기다릴 수 없을 때 써요.
        살아 있는 별과 영원히 남는 별 모두 본문과 반응 기록까지 지워요.
      </p>
      <form className="admin-toolbar" onSubmit={find}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="별 ID 또는 공유 링크"
          aria-label="별 ID 또는 공유 링크"
          maxLength={300}
        />
        <button type="submit" disabled={busy || !input.trim()}>
          찾기
        </button>
      </form>
      {error && <p className="notice error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {star && (
        <div className="admin-star">
          <p className="admin-star-content">{star.content || "(본문 없음)"}</p>
          <p className="muted admin-meta">
            {STATUS_LABEL[star.status] ?? star.status} · {formatTime(star.created_at)} · 공감{" "}
            {star.recommendations} · 신고 {star.reports}
          </p>
          <button className="danger" onClick={remove} disabled={busy}>
            이 별 지우기
          </button>
        </div>
      )}
    </section>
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
