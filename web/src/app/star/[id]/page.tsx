import type { Metadata } from "next";
import { cache } from "react";

import GoneStar from "@/components/GoneStar";
import HomeClient from "@/components/HomeClient";
import { lookupStar } from "@/lib/server";
import { APP_NAME, APP_TAGLINE } from "@/lib/site";
import { excerpt, formatRemaining } from "@/lib/stars";

interface Props {
  params: Promise<{ id: string }>;
}

// 미리보기 제목(generateMetadata)과 화면이 한 요청 안에서 별을 두 번 읽지 않게 합니다.
const lookupOnce = cache(lookupStar);

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const found = await lookupOnce(id);
  const base: Metadata = {
    robots: { index: false },
    twitter: { card: "summary_large_image" },
  };

  if (found.kind === "gone") {
    const title = "이 별은 사라졌어요";
    return {
      ...base,
      title: `${title} · ${APP_NAME}`,
      description: APP_TAGLINE,
      openGraph: { title, description: APP_TAGLINE },
    };
  }
  if (found.kind === "unknown" || found.star.status === "blinded") {
    return { ...base, title: `별 하나 · ${APP_NAME}`, description: APP_TAGLINE };
  }

  const { star } = found;
  const text = excerpt(star.content, 60);
  const kind =
    star.status === "permanent"
      ? "영원히 남은 별"
      : `사라지기 전에 봐 주세요 · ${formatRemaining(star.ttl_seconds)} 남음`;
  return {
    ...base,
    title: `${text} · ${APP_NAME}`,
    description: kind,
    openGraph: { title: text, description: kind, type: "article" },
  };
}

export default async function StarPage({ params }: Props) {
  const { id } = await params;
  const found = await lookupOnce(id);
  // 사라진 별 링크는 컨셉을 보여 주는 안내 페이지로 받습니다.
  if (found.kind === "gone") return <GoneStar />;
  return <HomeClient initialStarId={id} />;
}
