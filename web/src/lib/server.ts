/**
 * 서버(서버 컴포넌트, 미리보기 이미지)에서 API를 읽는 도우미.
 * 토큰 없이 읽어서 조회수나 밝기에는 들어가지 않습니다.
 */

import { API_URL } from "./api";
import type { Star, StarList } from "./types";

const TIMEOUT_MS = 2500;

export function serverApiBase(): string {
  return (process.env.API_URL_SERVER || API_URL).replace(/\/+$/, "");
}

export type StarLookup =
  | { kind: "found"; star: Star }
  /** API가 404: 사라졌거나 처음부터 없던 별 */
  | { kind: "gone" }
  /** API에 닿지 못함: 별이 있는지 모름 */
  | { kind: "unknown" };

export async function lookupStar(id: string): Promise<StarLookup> {
  try {
    const res = await fetch(`${serverApiBase()}/api/v1/posts/${encodeURIComponent(id)}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (res.status === 404) return { kind: "gone" };
    if (!res.ok) return { kind: "unknown" };
    const star = (await res.json()) as Star;
    if (star.status === "expired") return { kind: "gone" };
    return { kind: "found", star };
  } catch {
    return { kind: "unknown" };
  }
}

export async function fetchPermanent(page: number, perPage: number): Promise<StarList | null> {
  try {
    const res = await fetch(
      `${serverApiBase()}/api/v1/posts/permanent?page=${page}&per_page=${perPage}`,
      { next: { revalidate: 30 }, signal: AbortSignal.timeout(TIMEOUT_MS) },
    );
    return res.ok ? ((await res.json()) as StarList) : null;
  } catch {
    return null;
  }
}
