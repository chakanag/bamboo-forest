import type { Metadata } from "next";

import HomeClient from "@/components/HomeClient";
import { API_URL } from "@/lib/api";
import { APP_NAME, APP_TAGLINE } from "@/lib/site";
import type { Star } from "@/lib/types";

interface Props {
  params: Promise<{ id: string }>;
}

/** 공유 링크 미리보기용으로 별 내용을 읽습니다. 토큰 없이 읽어서 조회수에는 들어가지 않아요. */
async function fetchStar(id: string): Promise<Star | null> {
  const base = (process.env.API_URL_SERVER || API_URL).replace(/\/+$/, "");
  try {
    const res = await fetch(`${base}/api/v1/posts/${encodeURIComponent(id)}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2000),
    });
    return res.ok ? ((await res.json()) as Star) : null;
  } catch {
    return null;
  }
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const star = await fetchStar(id);
  if (!star || star.status === "blinded") {
    return { title: `별 하나 · ${APP_NAME}`, description: APP_TAGLINE };
  }
  const text = star.content.length > 60 ? `${star.content.slice(0, 60)}…` : star.content;
  const kind = star.status === "permanent" ? "영원히 남은 별" : "사라지기 전에 봐 주세요";
  return {
    title: `${text} · ${APP_NAME}`,
    description: kind,
    openGraph: { title: text, description: kind },
    robots: { index: false },
  };
}

export default async function StarPage({ params }: Props) {
  const { id } = await params;
  return <HomeClient initialStarId={id} />;
}
