"use client";

import { useState } from "react";

interface Props {
  code: string;
  /** 저장했다고 확인한 뒤 누르는 버튼 */
  doneLabel: string;
  busy?: boolean;
  onDone(): void;
}

/** 복구 코드를 보여 주고, 저장했는지 확인받습니다. 코드는 다시 볼 수 없습니다. */
export default function RecoveryCode({ code, doneLabel, busy = false, onDone }: Props) {
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied("복사했어요. 비밀번호 관리 앱처럼 안전한 곳에 붙여 두세요.");
    } catch {
      setCopied("복사하지 못했어요. 코드를 길게 눌러 직접 복사하거나 적어 두세요.");
    }
  }

  return (
    <>
      <p className="muted">기기를 잃어버렸거나 패스키를 쓸 수 없을 때 이 코드로 로그인해요.</p>
      <p className="recovery-code" aria-label="복구 코드">
        {code}
      </p>
      <div className="actions">
        <button type="button" onClick={copy}>
          복사
        </button>
      </div>
      {copied && (
        <p className="notice" role="status">
          {copied}
        </p>
      )}
      <ul className="account-warning">
        <li>
          <strong>지금 한 번만 보여요.</strong> 화면을 닫으면 다시 볼 수 없어요.
        </li>
        <li>
          <strong>패스키와 복구 코드를 모두 잃으면 계정을 되찾을 수 없어요.</strong> 이메일이나 전화번호를 받지 않아서
          운영자도 확인할 방법이 없어요.
        </li>
        <li>이 코드를 가진 사람은 내 계정에 들어올 수 있으니 아무에게도 알려 주지 마세요.</li>
      </ul>
      <label className="account-check">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        복구 코드를 안전한 곳에 저장했어요
      </label>
      <div className="actions account-end">
        <button type="button" className="primary" disabled={!saved || busy} onClick={onDone}>
          {busy ? "처리하는 중…" : doneLabel}
        </button>
      </div>
    </>
  );
}
