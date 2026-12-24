"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, getApi } from "@/lib/api";
import { createPasskey, PasskeyError, passkeySupported } from "@/lib/passkey";
import Dialog from "./Dialog";
import RecoveryCode from "./RecoveryCode";

interface Props {
  onClose(): void;
  onLogin(): void;
}

type Step =
  | { name: "intro" }
  /** 패스키로 가입을 마침: 복구 코드 보여 주기 */
  | { name: "done"; code: string }
  /** 복구 코드만으로 가입: 저장했다고 하면 계정을 만듦 */
  | { name: "code"; code: string };

export function messageOf(e: unknown, fallback: string): string {
  return e instanceof ApiError || e instanceof PasskeyError ? e.message : fallback;
}

/** 선택 가입. 이름·이메일 없이 패스키와 복구 코드만 씁니다. */
export default function SignupDialog({ onClose, onLogin }: Props) {
  const [step, setStep] = useState<Step>({ name: "intro" });
  const [canPasskey, setCanPasskey] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    passkeySupported().then((ok) => {
      if (!cancelled) setCanPasskey(ok);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(messageOf(e, "가입하지 못했어요. 잠시 후 다시 해 주세요."));
    } finally {
      setBusy(false);
    }
  }

  const withPasskey = () =>
    run(async () => {
      const api = getApi();
      const start = await api.startPasskeySignup();
      const credential = await createPasskey(start.public_key);
      try {
        const result = await api.finishPasskeySignup(start.ceremony_id, credential);
        setStep({ name: "done", code: result.recovery_code });
      } catch (e) {
        // 서버는 가입을 마쳤는데 답만 못 받았을 수 있어요. 만든 패스키로 들어와 볼 수 있습니다.
        if (e instanceof ApiError && e.status === 0) {
          throw new PasskeyError("연결이 끊겼어요. 방금 만든 패스키로 로그인해 보고, 안 되면 다시 가입해 주세요.");
        }
        throw e;
      }
    });

  const withCode = () =>
    run(async () => {
      const { recovery_code } = await getApi().startCodeSignup();
      setStep({ name: "code", code: recovery_code });
    });

  const finishCode = (code: string) =>
    run(async () => {
      const api = getApi();
      try {
        await api.finishCodeSignup(code);
      } catch (e) {
        // 앞선 시도가 서버에서는 끝났던 경우: 같은 코드로 바로 로그인됩니다.
        if (!(e instanceof ApiError) || e.status !== 401) throw e;
        await api.codeLogin(code, false);
      }
      onClose();
    });

  if (step.name !== "intro") {
    const made = step.name === "done";
    return (
      <Dialog title={made ? "가입했어요. 복구 코드를 저장해 주세요" : "복구 코드를 저장해 주세요"}>
        <RecoveryCode
          code={step.code}
          doneLabel={made ? "마치기" : "저장했어요, 가입하기"}
          busy={busy}
          onDone={made ? onClose : () => finishCode(step.code)}
        />
        {error && (
          <p className="notice error" role="alert">
            {error}
          </p>
        )}
      </Dialog>
    );
  }

  return (
    <Dialog title="가입하기" onClose={busy ? undefined : onClose}>
      <p>다른 기기에서도 내 별을 이어 볼 수 있어요. 가입하지 않아도 지금처럼 모두 쓸 수 있어요.</p>
      <ul className="account-points">
        <li>이름, 이메일, 전화번호를 받지 않아요.</li>
        <li>이 기기에서 띄운 별이 계정에 이어져요.</li>
        <li>가입했는지는 다른 사람에게 보이지 않아요.</li>
      </ul>
      {canPasskey === false && (
        <p className="muted">
          이 브라우저에서는 패스키를 쓸 수 없어서 복구 코드로 가입해요. 지문이나 얼굴로 쓰려면 사파리나 크롬에서 열어
          주세요.
        </p>
      )}
      <div className="account-choices">
        {canPasskey !== false && (
          <button type="button" className="primary" disabled={busy || canPasskey === null} onClick={withPasskey}>
            {busy ? "기다리는 중…" : "패스키로 가입 (지문·얼굴)"}
          </button>
        )}
        <button
          type="button"
          className={canPasskey === false ? "primary" : undefined}
          disabled={busy}
          onClick={withCode}
        >
          복구 코드만으로 가입
        </button>
      </div>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      <p className="muted account-foot">
        가입하면 <Link href="/terms">이용약관</Link>과 <Link href="/privacy">개인정보처리방침</Link>이 적용돼요. 이미
        가입했다면{" "}
        <button type="button" className="link-button" disabled={busy} onClick={onLogin}>
          로그인
        </button>
      </p>
      <div className="actions account-end">
        <button type="button" disabled={busy} onClick={onClose}>
          닫기
        </button>
      </div>
    </Dialog>
  );
}
