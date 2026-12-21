import { OG_CONTENT_TYPE, OG_SIZE, renderOgCard } from "@/lib/og";
import { lookupStar } from "@/lib/server";
import { excerpt, formatRemaining } from "@/lib/stars";

export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
export const alt = "별 하나";

interface Props {
  params: Promise<{ id: string }>;
}

/** 별 공유 링크의 미리보기 이미지. 가려진 별의 글은 그리지 않습니다. */
export default async function StarOgImage({ params }: Props) {
  const { id } = await params;
  const found = await lookupStar(id);

  if (found.kind !== "found") {
    return renderOgCard({
      headline: found.kind === "gone" ? "이 별은 사라졌어요" : "별 하나가 떠 있어요",
      caption: "관심받은 별은 영원히 남고, 잊힌 별은 사라져요",
      tone: found.kind === "gone" ? "gone" : "alive",
      seed: id,
    });
  }

  const { star } = found;
  if (star.status === "blinded") {
    return renderOgCard({
      headline: "신고가 모여 가려진 별이에요",
      caption: "다른 별을 보러 가요",
      tone: "gone",
      seed: id,
    });
  }

  const permanent = star.status === "permanent";
  return renderOgCard({
    headline: excerpt(star.content, 140),
    caption: permanent
      ? `영원히 남은 별 · 공감 ${star.recommendations.toLocaleString("ko-KR")}`
      : `사라지기 전에 봐 주세요 · ${formatRemaining(star.ttl_seconds)} 남음`,
    tone: permanent ? "permanent" : "alive",
    seed: id,
  });
}
