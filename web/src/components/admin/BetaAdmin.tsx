"use client";

import { type FormEvent, useEffect, useState } from "react";

import {
  type AdminClient,
  type FeedbackItem,
  type Invite,
  type MetricsSummary,
  inviteLink,
  inviteState,
} from "@/lib/admin";
import { ApiError } from "@/lib/api";
import { siteUrl } from "@/lib/site";

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.message : fallback;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" });
}

/** 관리자 화면의 베타 부분: 지표, 초대 코드, 의견 */
export default function BetaAdmin({ admin }: { admin: AdminClient }) {
  return (
    <>
      <BetaMetrics admin={admin} />
      <div className="admin-grid">
        <Invites admin={admin} />
        <FeedbackInbox admin={admin} />
      </div>
    </>
  );
}

const COLUMNS: { key: keyof MetricsSummary["days"][number]; label: string }[] = [
  { key: "active", label: "활동 기기" },
  { key: "new_devices", label: "새 기기" },
  { key: "invites_used", label: "초대 사용" },
  { key: "stars", label: "별" },
  { key: "recommends", label: "공감" },
  { key: "reports", label: "신고" },
  { key: "permanent", label: "영원히" },
  { key: "faded", label: "사라짐" },
  { key: "feedback", label: "의견" },
  { key: "errors", label: "오류" },
];

function BetaMetrics({ admin }: { admin: AdminClient }) {
  const [data, setData] = useState<MetricsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    admin
      .metrics(14)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "지표를 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, version]);

  const permanentRate =
    data && data.totals.stars > 0 ? Math.round((data.totals.permanent / data.totals.stars) * 1000) / 10 : null;

  return (
    <section className="admin-card">
      <h2>베타 지표</h2>
      <p className="muted admin-help">
        최근 14일, 한국 시간 기준 하루 단위 숫자예요. 활동 기기 수는 대략값이고, 누가 활동했는지는 남지 않아요.
      </p>
      {error && <p className="notice error" role="alert">{error}</p>}
      {data && (
        <>
          <div className="admin-stats">
            <div>
              <strong>{data.weekly_active}</strong>
              <span className="muted">7일 활동 기기</span>
            </div>
            <div>
              <strong>{data.totals.stars}</strong>
              <span className="muted">14일 별</span>
            </div>
            <div>
              <strong>{permanentRate === null ? "-" : `${permanentRate}%`}</strong>
              <span className="muted">영원히 남은 비율</span>
            </div>
            <div>
              <strong>{data.totals.errors}</strong>
              <span className="muted">14일 서버 오류</span>
            </div>
          </div>
          <div className="admin-scroll">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  {COLUMNS.map((c) => (
                    <th key={c.key}>{c.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.days.map((day) => (
                  <tr key={day.date}>
                    <td>{day.date.slice(5)}</td>
                    {COLUMNS.map((c) => (
                      <td key={c.key}>{day[c.key]}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.recent_errors.length > 0 && (
            <details className="admin-errors">
              <summary>최근 서버 오류 {data.recent_errors.length}개</summary>
              <ul>
                {data.recent_errors.map((e, i) => (
                  <li key={`${e.at}-${i}`}>
                    <span className="muted">{formatTime(e.at)}</span> {e.method} {e.path} · {e.kind}
                  </li>
                ))}
              </ul>
              <p className="muted">자세한 내용은 서버에서 api 로그를 보세요.</p>
            </details>
          )}
        </>
      )}
      <button onClick={() => setVersion((v) => v + 1)}>새로 고침</button>
    </section>
  );
}

function Invites({ admin }: { admin: AdminClient }) {
  const [invites, setInvites] = useState<Invite[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [code, setCode] = useState("");
  const [note, setNote] = useState("");
  const [maxUses, setMaxUses] = useState("20");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    admin
      .listInvites()
      .then((res) => {
        if (!cancelled) {
          setInvites(res.invites);
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "초대 코드를 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, version]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const uses = Number(maxUses);
      const created = await admin.createInvite({
        code: code.trim() || undefined,
        note: note.trim(),
        max_uses: Number.isInteger(uses) && uses >= 0 ? uses : 0,
      });
      setCode("");
      setNote("");
      setNotice(`초대 코드 ${created.code}을(를) 만들었어요.`);
      setVersion((v) => v + 1);
    } catch (err) {
      setError(message(err, "초대 코드를 만들지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  async function toggle(invite: Invite) {
    try {
      await admin.updateInvite(invite.id, { active: !invite.active });
      setNotice(`${invite.code}을(를) ${invite.active ? "껐어요" : "켰어요"}.`);
      setVersion((v) => v + 1);
    } catch (err) {
      setError(message(err, "초대 코드를 바꾸지 못했어요."));
    }
  }

  async function copy(invite: Invite) {
    const link = inviteLink(siteUrl(), invite.code);
    try {
      await navigator.clipboard.writeText(link);
      setNotice(`초대 링크를 복사했어요: ${link}`);
    } catch {
      setNotice(`초대 링크: ${link}`);
    }
  }

  return (
    <section className="admin-card">
      <h2>초대 코드</h2>
      <p className="muted admin-help">
        서버에서 BETA_INVITE_REQUIRED를 켜면 이 코드가 있어야 별을 띄울 수 있어요. 코드를 끄면 그 코드로는 새로 못
        들어오지만, 이미 들어온 사람은 계속 쓸 수 있어요.
      </p>
      <form className="admin-add" onSubmit={create}>
        <input
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder="코드 (비우면 자동)"
          aria-label="초대 코드"
          maxLength={32}
        />
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="메모 (예: 1차 지인)"
          aria-label="메모"
          maxLength={100}
        />
        <input
          value={maxUses}
          onChange={(e) => setMaxUses(e.target.value.replace(/[^0-9]/g, ""))}
          inputMode="numeric"
          aria-label="사용 한도 (0이면 무제한)"
          title="사용 한도 (0이면 무제한)"
          style={{ maxWidth: "5rem" }}
        />
        <button className="primary" type="submit" disabled={busy}>
          만들기
        </button>
      </form>
      {notice && <p className="notice" role="status">{notice}</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
      {invites.length === 0 ? (
        <p className="muted list-empty">아직 초대 코드가 없어요.</p>
      ) : (
        <ul className="admin-words">
          {invites.map((invite) => (
            <li key={invite.id} className={inviteState(invite) === "쓸 수 있음" ? "" : "inactive"}>
              <div className="admin-word">
                <strong className="admin-code">{invite.code}</strong>
                <span className="admin-badge">{inviteState(invite)}</span>
              </div>
              <div className="admin-meta muted">
                {invite.uses}
                {invite.max_uses > 0 ? `/${invite.max_uses}` : ""}명 사용
                {invite.note && ` · ${invite.note}`}
                {invite.expires_at && ` · ${formatTime(invite.expires_at)}까지`}
              </div>
              <div className="admin-row-actions">
                <button onClick={() => copy(invite)}>링크 복사</button>
                <button onClick={() => toggle(invite)}>{invite.active ? "끄기" : "켜기"}</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const KIND_LABEL: Record<FeedbackItem["kind"], string> = { bug: "버그", idea: "제안", other: "기타" };

function FeedbackInbox({ admin }: { admin: AdminClient }) {
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [total, setTotal] = useState(0);
  const [onlyNew, setOnlyNew] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    admin
      .listFeedback({ status: onlyNew ? "new" : null })
      .then((res) => {
        if (!cancelled) {
          setItems(res.items);
          setTotal(res.total);
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(message(e, "의견을 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [admin, onlyNew, version]);

  async function act(fn: () => Promise<unknown>, fallback: string) {
    try {
      await fn();
      setVersion((v) => v + 1);
    } catch (err) {
      setError(message(err, fallback));
    }
  }

  return (
    <section className="admin-card">
      <h2>의견</h2>
      <p className="muted admin-help">테스터가 &quot;의견 보내기&quot;로 남긴 글이에요. 누가 보냈는지는 남지 않아요.</p>
      <label className="admin-toolbar">
        <input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} />새 의견만 보기
      </label>
      {error && <p className="notice error" role="alert">{error}</p>}
      {items.length === 0 ? (
        <p className="muted list-empty">{onlyNew ? "새 의견이 없어요." : "아직 의견이 없어요."}</p>
      ) : (
        <ul className="admin-feedback">
          {items.map((item) => (
            <li key={item.id} className={item.status === "done" ? "done" : ""}>
              <div className="admin-meta muted">
                <span className="admin-badge">{KIND_LABEL[item.kind]}</span> {formatTime(item.created_at)}
                {item.page && ` · ${item.page}`}
              </div>
              <p>{item.message}</p>
              <div className="admin-row-actions">
                <button
                  onClick={() =>
                    act(
                      () => admin.setFeedbackStatus(item.id, item.status === "new" ? "done" : "new"),
                      "의견 상태를 바꾸지 못했어요.",
                    )
                  }
                >
                  {item.status === "new" ? "처리 완료" : "다시 새 의견으로"}
                </button>
                <button
                  className="danger"
                  onClick={() => {
                    if (window.confirm("이 의견을 지울까요? 되돌릴 수 없어요.")) {
                      void act(() => admin.deleteFeedback(item.id), "의견을 지우지 못했어요.");
                    }
                  }}
                >
                  지우기
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <p className="muted">{total}개</p>
    </section>
  );
}
