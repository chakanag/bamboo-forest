import Link from "next/link";

import { constellationEdges, constellationPosition, excerpt } from "@/lib/stars";
import type { Star } from "@/lib/types";

const W = 1000;
const H = 520;

interface Props {
  stars: Star[];
}

/**
 * 영원히 남은 별을 이은 별자리 그림 (서버에서 SVG로 그립니다).
 * 캔버스나 자바스크립트가 없어도 보이고, 별마다 공유 링크로 이어집니다.
 */
export default function ConstellationSky({ stars }: Props) {
  const points = stars.map((s) => {
    const p = constellationPosition(s.id);
    return { id: s.id, x: p.x * W, y: p.y * H, star: s };
  });
  const byId = new Map(points.map((p) => [p.id, p]));
  const edges = constellationEdges(points);
  const maxRec = Math.max(1, ...stars.map((s) => s.recommendations));

  return (
    <figure className="constellation-sky">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`영원히 남은 별 ${stars.length}개를 이은 별자리`}>
        <defs>
          <radialGradient id="sky-glow">
            <stop offset="0%" stopColor="#ffd27a" stopOpacity="0.9" />
            <stop offset="35%" stopColor="#ffd27a" stopOpacity="0.25" />
            <stop offset="100%" stopColor="#ffd27a" stopOpacity="0" />
          </radialGradient>
        </defs>
        <g className="constellation-lines">
          {edges.map(([a, b]) => {
            const pa = byId.get(a)!;
            const pb = byId.get(b)!;
            return <line key={`${a}|${b}`} x1={pa.x} y1={pa.y} x2={pb.x} y2={pb.y} />;
          })}
        </g>
        {points.map((p) => {
          // 공감을 많이 받은 별일수록 조금 더 큽니다.
          const r = 3 + 3 * Math.sqrt(p.star.recommendations / maxRec);
          return (
            <Link key={p.id} href={`/star/${encodeURIComponent(p.id)}`} className="constellation-star">
              <title>{excerpt(p.star.content, 60)}</title>
              <circle cx={p.x} cy={p.y} r={r * 5} fill="url(#sky-glow)" />
              <circle cx={p.x} cy={p.y} r={r} className="core" />
            </Link>
          );
        })}
      </svg>
    </figure>
  );
}
