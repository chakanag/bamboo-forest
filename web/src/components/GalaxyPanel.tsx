"use client";

import { galaxyLabel, planetCount } from "@/lib/cosmos";
import { excerpt } from "@/lib/stars";
import type { Galaxy, LiveStar } from "@/lib/types";

interface Props {
  galaxy: Galaxy;
  stars: LiveStar[];
  onSelect(id: string): void;
  onClose(): void;
}

/** 은하 하나: 이어진 행성계 목록. 행성계를 누르면 그 행성계로 다가갑니다. */
export default function GalaxyPanel({ galaxy, stars, onSelect, onClose }: Props) {
  const members = galaxy.star_ids
    .map((id) => stars.find((s) => s.id === id))
    .filter((s): s is LiveStar => !!s && s.status !== "blinded")
    .sort((a, b) => planetCount(b) - planetCount(a));

  return (
    <aside className="panel" aria-label="은하 자세히 보기">
      <button className="panel-close" onClick={onClose} aria-label="닫기">
        ×
      </button>
      <p className="panel-kind">은하</p>
      <p className="panel-content">{galaxyLabel(galaxy, stars)}</p>
      <p className="muted">
        서로 이어진 행성계들이 모여 은하가 되었어요. 행성계를 누르면 그 별의 이야기로 들어가요.
      </p>
      <ul className="galaxy-members">
        {members.map((s) => (
          <li key={s.id}>
            <button onClick={() => onSelect(s.id)}>
              <span>{excerpt(s.content, 40)}</span>
              <span className="muted">이야기 {planetCount(s)}개</span>
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}
