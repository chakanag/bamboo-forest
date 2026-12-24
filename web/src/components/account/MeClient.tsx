"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { getApi } from "@/lib/api";
import { excerpt, formatRemaining, remainingSeconds } from "@/lib/stars";
import type { MyStars, Star } from "@/lib/types";
import { useNow } from "@/lib/useNow";
import { useSession } from "@/lib/useSession";
import AccountSection from "./AccountSection";
import LoginDialog from "./LoginDialog";
import SignupDialog, { messageOf } from "./SignupDialog";

interface Loaded {
  data: MyStars;
  at: number;
  /** 어떤 상태에서 불러왔는지. 로그아웃하면 이전 목록을 보여 주지 않으려고 둡니다. */
  signedIn: boolean;
}

function StarState({ star, at, now }: { star: Star; at: number; now: number }) {
  if (star.status === "blinded") return <>신고가 모여 가려짐</>;
  if (star.status === "permanent") return <>영원히 남는 별 · 공감 {star.recommendations}</>;
  return (
    <>
      {formatRemaining(remainingSeconds({ ...star, fetchedAt: at }, now))} 남음 · 공감 {star.recommendations}
    </>
  );
}

/** 내 별: 내가 띄운 별과 쓴 이야기, 선택 가입, 계정 관리 */
export default function MeClient() {
  const signedIn = useSession();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"signup" | "login" | null>(null);
  const [left, setLeft] = useState(false);
  /** 가입을 아직 안 열었으면 여는 날 */
  const [opensOn, setOpensOn] = useState<string | null>(null);
  const at = loaded?.at ?? 0;
  const now = useNow(5000);

  useEffect(() => {
    if (signedIn === null) return;
    let cancelled = false;
    getApi()
      .myStars()
      .then((data) => {
        if (cancelled) return;
        setLoaded({ data, at: Date.now(), signedIn });
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(messageOf(e, "내 별을 불러오지 못했어요."));
      });
    return () => {
      cancelled = true;
    };
  }, [signedIn]);

  useEffect(() => {
    let cancelled = false;
    getApi()
      .beta()
      .then((info) => {
        if (!cancelled) setOpensOn(info.signup_opens_on ?? null);
      })
      .catch(() => {
        // 못 읽어도 화면은 그대로 씁니다. 아직 안 열었으면 가입할 때 서버가 알려 줍니다.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const data = loaded?.signedIn === signedIn ? loaded?.data : undefined;
  const empty = data && data.stars.length === 0 && data.stories.length === 0;

  return (
    <main className="me">
      <Link href="/" className="back-link">
        ← 우주로
      </Link>
      <h1>내 별</h1>
      <p className="muted">
        {signedIn ? "가입한 기기에서 쓴 별과 이야기예요." : "이 브라우저에서 쓴 별과 이야기예요."} 나에게만 보이고,
        사라진 별은 여기에도 남지 않아요.
      </p>

      {left && (
        <p className="notice" role="status">
          탈퇴했어요. 그동안 별을 띄워 주셔서 고마워요.
        </p>
      )}

      {signedIn === false && (
        <section className="me-card" aria-labelledby="signup-title">
          <h2 id="signup-title">다른 기기에서도 내 별 이어 보기</h2>
          <p className="muted">
            지금은 브라우저 데이터를 지우거나 기기를 바꾸면 내 별과 이어지지 않아요. 가입하면 이어 볼 수 있어요. 이름이나
            이메일은 받지 않아요.
          </p>
          {opensOn && (
            <p>
              <strong>{new Date(`${opensOn}T00:00:00+09:00`).toLocaleDateString("ko-KR", { month: "long", day: "numeric", timeZone: "Asia/Seoul" })}부터 가입할 수 있어요.</strong>
            </p>
          )}
          <div className="actions">
            <button className="primary" disabled={opensOn !== null} onClick={() => setDialog("signup")}>
              가입하기
            </button>
            <button onClick={() => setDialog("login")}>로그인</button>
          </div>
        </section>
      )}

      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      {!data && !error && <p className="muted">내 별을 찾는 중…</p>}
      {empty && <p className="me-empty muted">아직 띄운 별이 없어요. 우주에서 첫 별을 띄워 보세요.</p>}

      {data && data.stars.length > 0 && (
        <section aria-labelledby="my-stars">
          <h2 id="my-stars">띄운 별 {data.stars.length}개</h2>
          <ul className="me-list">
            {data.stars.map((s) => (
              <li key={s.id}>
                <Link href={`/star/${encodeURIComponent(s.id)}`}>
                  <span className="star-list-content">
                    {s.status === "blinded" ? "가려진 별" : excerpt(s.content, 120)}
                  </span>
                  <span className="muted">
                    <StarState star={s} at={at} now={now} />
                    {s.planets > 0 ? ` · 이야기 ${s.planets}` : ""}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data && data.stories.length > 0 && (
        <section aria-labelledby="my-stories">
          <h2 id="my-stories">쓴 이야기 {data.stories.length}개</h2>
          <ul className="me-list">
            {data.stories.map(({ reply, star }) => (
              <li key={reply.id}>
                <Link href={`/star/${encodeURIComponent(star.id)}`}>
                  <span className="star-list-content">
                    {reply.status === "blinded" ? "가려진 이야기" : excerpt(reply.content, 120)}
                  </span>
                  <span className="muted">
                    {star.status === "blinded" ? "가려진 별" : `“${excerpt(star.content, 30)}”`}에 이어 씀 · 공감{" "}
                    {reply.recommendations}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {signedIn && <AccountSection onDeleted={() => setLeft(true)} />}

      {dialog === "signup" && (
        <SignupDialog onClose={() => setDialog(null)} onLogin={() => setDialog("login")} />
      )}
      {dialog === "login" && (
        <LoginDialog onClose={() => setDialog(null)} onSignup={() => setDialog("signup")} />
      )}
    </main>
  );
}
