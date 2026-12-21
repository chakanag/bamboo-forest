import Link from "next/link";

import { APP_NAME } from "@/lib/site";

/** 사라진 별의 공유 링크로 들어왔을 때 (서버에서 그립니다) */
export default function GoneStar() {
  return (
    <main className="gone-star">
      <div className="gone-star-mark" aria-hidden="true" />
      <h1>이 별은 사라졌어요</h1>
      <p className="muted">
        {APP_NAME}에서는 관심을 받지 못한 별이 조용히 사라지고, 관심을 받은 별만 영원히 남아요. 이 별은
        이미 우주에서 떠났어요.
      </p>
      <div className="actions">
        <Link className="button primary" href="/">
          지금 떠 있는 별 보기
        </Link>
        <Link className="button" href="/constellation">
          영원히 남은 별자리
        </Link>
      </div>
    </main>
  );
}
