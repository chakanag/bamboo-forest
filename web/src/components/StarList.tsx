"use client";

import { formatRemaining, remainingSeconds } from "@/lib/stars";
import type { LiveStar } from "@/lib/types";
import { useNow } from "@/lib/useNow";

interface Props {
  stars: LiveStar[];
  onSelect(id: string): void;
}

function remainingLabel(star: LiveStar, now: number): string {
  const left = remainingSeconds(star, now);
  // 0초가 된 별은 곧 목록에서 빠집니다. 그 짧은 사이에 "사라졌어요 남음"처럼 보이지 않게 합니다.
  return left < 10 ? "곧 사라져요" : `${formatRemaining(left)} 남음`;
}

/** 별 우주를 글 목록으로 보기 (캔버스를 못 쓰거나 화면 읽기 도구를 쓸 때) */
export default function StarList({ stars, onSelect }: Props) {
  const now = useNow(5000);
  const sorted = [...stars].sort((a, b) => {
    if (a.status === "permanent" && b.status !== "permanent") return 1;
    if (b.status === "permanent" && a.status !== "permanent") return -1;
    return remainingSeconds(a, now) - remainingSeconds(b, now);
  });

  if (sorted.length === 0) return <p className="list-empty muted">아직 떠 있는 별이 없어요.</p>;

  return (
    <ul className="star-list">
      {sorted.map((s) => (
        <li key={s.id}>
          <button onClick={() => onSelect(s.id)}>
            <span className="star-list-content">
              {s.status === "blinded" ? "가려진 별" : s.content}
            </span>
            <span className="muted">
              {s.status === "permanent"
                ? "영원히 남는 별"
                : remainingLabel(s, now)}{" "}
              · 공감 {s.recommendations}
              {(s.planets ?? 0) > 0 ? ` · 이야기 ${s.planets}` : ""}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
