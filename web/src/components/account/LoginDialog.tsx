"use client";

import { useState } from "react";

import { getApi } from "@/lib/api";
import { signWithPasskey } from "@/lib/passkey";
import Dialog from "./Dialog";
import { messageOf } from "./SignupDialog";

interface Props {
  onClose(): void;
  onSignup(): void;
}

/** 로그인: 패스키 또는 복구 코드 */
export default function LoginDialog({ onClose, onSignup }: Props) {
  const [hasDevice] = useState(() => getApi().hasDeviceToken());
  const [link, setLink] = useState(true);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await work();
      onClose();
    } catch (e) {
      setError(messageOf(e, "로그인하지 못했어요. 잠시 후 다시 해 주세요."));
      setBusy(false);
    }
  }

  const withPasskey = () =>
    run(async () => {
      const api = getApi();
      const start = await api.startPasskeyLogin();
      await api.finishPasskeyLogin(start.ceremony_id, await signWithPasskey(start.public_key), link);
    });

  function withCode(e: React.FormEvent) {
    e.preventDefault();
    if (code.trim() && !busy) void run(() => getApi().codeLogin(code.trim(), link));
  }

  return (
    <Dialog title="로그인" onClose={busy ? undefined : onClose}>
      {hasDevice && (
        <label className="account-check">
          <input type="checkbox" checked={link} disabled={busy} onChange={(e) => setLink(e.target.checked)} />
          <span>
            이 기기에서 띄운 별도 내 계정에 이을게요
            <span className="muted"> · 여럿이 쓰는 기기면 꺼 주세요. 이으면 되돌릴 수 없어요.</span>
          </span>
        </label>
      )}
      <div className="account-choices">
        <button type="button" className="primary" disabled={busy} onClick={withPasskey}>
          {busy ? "기다리는 중…" : "패스키로 로그인"}
        </button>
      </div>
      <form className="account-code-form" onSubmit={withCode}>
        <label htmlFor="login-code">복구 코드로 로그인</label>
        <input
          id="login-code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          maxLength={64}
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          placeholder="ABCDE-FGHJK-MNPQR-STUVW-XYZ23"
        />
        <p className="muted">다른 사람이 보내 준 코드는 넣지 마세요. 내 별이 그 사람 계정에 이어질 수 있어요.</p>
        <div className="actions account-end">
          <button type="button" disabled={busy} onClick={onClose}>
            닫기
          </button>
          <button type="submit" disabled={busy || !code.trim()}>
            코드로 로그인
          </button>
        </div>
      </form>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      <p className="muted account-foot">
        아직 가입하지 않았다면{" "}
        <button type="button" className="link-button" disabled={busy} onClick={onSignup}>
          가입하기
        </button>
      </p>
    </Dialog>
  );
}
