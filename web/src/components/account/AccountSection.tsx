"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { createPasskey, signWithPasskey } from "@/lib/passkey";
import type { AccountInfo } from "@/lib/types";
import Dialog from "./Dialog";
import RecoveryCode from "./RecoveryCode";
import { messageOf } from "./SignupDialog";

const day = (iso: string) => new Date(iso).toLocaleDateString("ko-KR", { dateStyle: "medium" });

type Work = () => Promise<void>;

/** 본인 확인: 등록한 패스키나 복구 코드로 */
function ReauthDialog({ hasPasskey, onDone, onClose }: { hasPasskey: boolean; onDone(): void; onClose(): void }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(check: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await check();
    } catch (e) {
      setError(messageOf(e, "확인하지 못했어요."));
      setBusy(false);
      return;
    }
    onDone();
  }

  const withPasskey = () =>
    run(async () => {
      const api = getApi();
      const start = await api.startReauth();
      await api.finishReauth(start.ceremony_id, await signWithPasskey(start.public_key));
    });

  return (
    <Dialog title="한 번 더 확인할게요" onClose={busy ? undefined : onClose}>
      <p className="muted">계정을 지키려고 중요한 일을 하기 전에 본인인지 확인해요.</p>
      {hasPasskey && (
        <div className="account-choices">
          <button type="button" className="primary" disabled={busy} onClick={withPasskey}>
            패스키로 확인
          </button>
        </div>
      )}
      <form
        className="account-code-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (code.trim() && !busy) void run(() => getApi().codeReauth(code.trim()));
        }}
      >
        <label htmlFor="reauth-code">복구 코드로 확인</label>
        <input
          id="reauth-code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          maxLength={64}
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
        />
        <div className="actions account-end">
          <button type="button" disabled={busy} onClick={onClose}>
            취소
          </button>
          <button type="submit" disabled={busy || !code.trim()}>
            코드로 확인
          </button>
        </div>
      </form>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

function DeleteDialog({ onDelete, onClose }: { onDelete(stars: "delete" | "keep"): void; onClose(): void }) {
  const [stars, setStars] = useState<"delete" | "keep">("delete");
  return (
    <Dialog title="탈퇴하기" onClose={onClose}>
      <p>계정, 패스키 등록, 로그인 기록을 바로 지워요. 되돌릴 수 없어요.</p>
      <div className="account-options" role="radiogroup" aria-label="내 별을 어떻게 할까요">
        <label className="account-check">
          <input type="radio" name="stars" checked={stars === "delete"} onChange={() => setStars("delete")} />
          <span>
            내 별과 이야기도 지우기
            <span className="muted"> · 내 별에 다른 사람이 이어 쓴 이야기도 함께 사라져요.</span>
          </span>
        </label>
        <label className="account-check">
          <input type="radio" name="stars" checked={stars === "keep"} onChange={() => setStars("keep")} />
          <span>
            별은 남기고 떠나기
            <span className="muted"> · 누가 썼는지 기록을 지워서, 나중에 내 별이라고 확인할 수 없어요.</span>
          </span>
        </label>
      </div>
      <div className="actions account-end">
        <button type="button" onClick={onClose}>
          취소
        </button>
        <button type="button" className="danger" onClick={() => onDelete(stars)}>
          탈퇴하기
        </button>
      </div>
    </Dialog>
  );
}

/** 로그인한 사람의 계정 관리: 패스키, 복구 코드, 기기, 탈퇴 */
export default function AccountSection({ onDeleted }: { onDeleted(): void }) {
  const [info, setInfo] = useState<AccountInfo | null>(null);
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  /** 본인 확인을 마치면 이어서 할 일 */
  const [waiting, setWaiting] = useState<{ work: Work; done?: string } | null>(null);
  const [newCode, setNewCode] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setInfo(await getApi().account());
    } catch (e) {
      setNotice({ text: messageOf(e, "계정 정보를 불러오지 못했어요."), error: true });
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getApi()
      .account()
      .then((a) => {
        if (!cancelled) setInfo(a);
      })
      .catch((e) => {
        if (!cancelled) setNotice({ text: messageOf(e, "계정 정보를 불러오지 못했어요."), error: true });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /** 서버가 본인 확인을 요구하면 확인한 뒤 같은 일을 이어서 합니다. */
  async function run(work: Work, done?: string) {
    setBusy(true);
    setNotice(null);
    try {
      await work();
      if (done) setNotice({ text: done });
    } catch (e) {
      if (e instanceof ApiError && e.code === "REAUTH_REQUIRED") {
        setWaiting({ work, done });
      } else {
        setNotice({ text: messageOf(e, "처리하지 못했어요. 잠시 후 다시 해 주세요."), error: true });
      }
    } finally {
      setBusy(false);
    }
  }

  const addPasskey = () =>
    run(async () => {
      const api = getApi();
      const start = await api.startAddPasskey();
      await api.finishAddPasskey(start.ceremony_id, await createPasskey(start.public_key));
      await load();
    }, "이 기기의 패스키를 등록했어요.");

  const removePasskey = (id: number) => {
    if (!window.confirm("이 패스키로는 더 이상 로그인할 수 없게 돼요. 지울까요?")) return;
    void run(async () => {
      await getApi().deletePasskey(id);
      await load();
    }, "패스키를 지웠어요. 기기의 암호 관리자에 남은 항목은 직접 지워 주세요.");
  };

  const renewCode = () => {
    if (!window.confirm("새 복구 코드를 받으면 이전 코드는 바로 쓸 수 없어요. 새로 받을까요?")) return;
    void run(async () => {
      const { recovery_code } = await getApi().renewRecoveryCode();
      setNewCode(recovery_code);
      await load();
    });
  };

  const logoutOthers = () =>
    run(async () => {
      await getApi().logoutOthers();
      await load();
    }, "다른 기기를 모두 로그아웃했어요.");

  const remove = (stars: "delete" | "keep") => {
    setLeaving(false);
    void run(async () => {
      await getApi().deleteAccount(stars);
      onDeleted();
    });
  };

  return (
    <section className="me-card" aria-labelledby="account-title">
      <h2 id="account-title">내 계정</h2>
      {info && (
        <>
          <p className="muted">
            {day(info.created_at)}에 가입 · 로그인한 기기 {info.sessions}대
          </p>

          <h3>패스키</h3>
          {info.passkeys.length === 0 ? (
            <p className="muted">등록한 패스키가 없어요. 등록하면 복구 코드 없이 지문이나 얼굴로 로그인해요.</p>
          ) : (
            <ul className="account-passkeys">
              {info.passkeys.map((p) => (
                <li key={p.id}>
                  <span>
                    {day(p.created_at)} 등록
                    <span className="muted">
                      {p.synced ? " · 다른 기기와 동기화됨" : " · 이 기기에만 있음"}
                      {p.last_used_at ? ` · 마지막 사용 ${day(p.last_used_at)}` : ""}
                    </span>
                  </span>
                  <button className="quiet" disabled={busy} onClick={() => removePasskey(p.id)}>
                    지우기
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="actions">
            <button disabled={busy} onClick={addPasskey}>
              이 기기에 패스키 등록
            </button>
          </div>

          <h3>복구 코드</h3>
          <p className="muted">
            {day(info.recovery_created_at)}에 받은 코드를 쓰고 있어요. 패스키와 복구 코드를 모두 잃으면 계정을 되찾을 수
            없어요.
          </p>
          <div className="actions">
            <button disabled={busy} onClick={renewCode}>
              새 복구 코드 받기
            </button>
          </div>

          <h3>로그아웃과 탈퇴</h3>
          <div className="actions">
            <button disabled={busy} onClick={() => run(() => getApi().logout())}>
              로그아웃
            </button>
            {info.sessions > 1 && (
              <button disabled={busy} onClick={logoutOthers}>
                다른 기기 모두 로그아웃
              </button>
            )}
            <button className="quiet" disabled={busy} onClick={() => setLeaving(true)}>
              탈퇴하기
            </button>
          </div>
        </>
      )}
      {notice && (
        <p className={notice.error ? "notice error" : "notice"} role={notice.error ? "alert" : "status"}>
          {notice.text}
        </p>
      )}

      {leaving && <DeleteDialog onDelete={remove} onClose={() => setLeaving(false)} />}
      {waiting && (
        <ReauthDialog
          hasPasskey={(info?.passkeys.length ?? 0) > 0}
          onDone={() => {
            setWaiting(null);
            void run(waiting.work, waiting.done);
          }}
          onClose={() => setWaiting(null)}
        />
      )}
      {newCode && (
        <Dialog title="새 복구 코드를 저장해 주세요">
          <RecoveryCode code={newCode} doneLabel="마치기" onDone={() => setNewCode(null)} />
        </Dialog>
      )}
    </section>
  );
}
