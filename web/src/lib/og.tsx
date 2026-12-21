/**
 * 공유 미리보기 이미지(Open Graph) 공통 부분
 *
 * 카카오톡·X·슬랙 등에 링크를 붙였을 때 보이는 1200×630 이미지를 next/og로 그립니다.
 * 한글을 그리려면 글꼴 파일이 필요해서 Pretendard Std(OFL, 자주 쓰는 한글 2,350자)를 씁니다.
 */

import { readFile } from "node:fs/promises";
import path from "node:path";

import { ImageResponse } from "next/og";

import { headlineSize } from "./ogText";
import { APP_NAME, APP_TAGLINE } from "./site";
import { hashString, seededRandom } from "./stars";

export const OG_SIZE = { width: 1200, height: 630 };
export const OG_CONTENT_TYPE = "image/png";

const FONT_PATH = path.join(
  process.cwd(),
  "node_modules/pretendard-std/dist/public/static/PretendardStd-SemiBold.otf",
);

let fontData: Promise<Buffer | null> | null = null;

function loadFont(): Promise<Buffer | null> {
  if (!fontData) {
    fontData = readFile(FONT_PATH).catch((e) => {
      console.error("미리보기 글꼴을 읽지 못했어요", e);
      fontData = null;
      return null;
    });
  }
  return fontData;
}

export type OgTone = "alive" | "permanent" | "gone" | "site";

const TONE = {
  alive: { star: "#d6e6ff", accent: "#9fc2ff" },
  permanent: { star: "#ffd27a", accent: "#ffd27a" },
  gone: { star: "#6f7685", accent: "#8a90a0" },
  site: { star: "#ffd27a", accent: "#ffd27a" },
} as const;

interface OgCard {
  /** 크게 보일 글 (별 내용 등) */
  headline: string;
  /** 아래 작은 줄 (남은 시간 등) */
  caption: string;
  tone: OgTone;
  /** 배경 별 배치를 고정하는 값 (같은 별은 늘 같은 하늘) */
  seed: string;
}

export async function renderOgCard({ headline, caption, tone, seed }: OgCard) {
  const font = await loadFont();
  const colors = TONE[tone];
  const rand = seededRandom(hashString(seed));
  const dust = Array.from({ length: 70 }, () => ({
    x: Math.round(rand() * OG_SIZE.width),
    y: Math.round(rand() * OG_SIZE.height),
    r: rand() < 0.85 ? 1 : 2,
    a: 0.15 + rand() * 0.45,
  }));

  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "64px 72px",
          background: "radial-gradient(circle at 70% 30%, #141a3d 0%, #070814 55%, #03040a 100%)",
          color: "#eef1ff",
          fontFamily: font ? "Pretendard" : "sans-serif",
          position: "relative",
        }}
      >
        {dust.map((d, i) => (
          <div
            key={i}
            style={{
              position: "absolute",
              left: d.x,
              top: d.y,
              width: d.r * 2,
              height: d.r * 2,
              borderRadius: d.r,
              background: `rgba(255,255,255,${d.a.toFixed(2)})`,
            }}
          />
        ))}
        <div
          style={{
            position: "absolute",
            right: 120,
            top: 90,
            width: 220,
            height: 220,
            borderRadius: 110,
            background: `radial-gradient(circle, ${colors.star} 0%, ${colors.star}55 18%, ${colors.star}00 70%)`,
            display: "flex",
          }}
        />
        <div style={{ display: "flex", fontSize: 30, color: colors.accent }}>{APP_NAME}</div>
        <div
          style={{
            display: "flex",
            fontSize: headlineSize(headline),
            lineHeight: 1.35,
            maxWidth: 900,
            wordBreak: "keep-all",
          }}
        >
          {headline}
        </div>
        <div style={{ display: "flex", fontSize: 28, color: "#aab2d5" }}>{caption}</div>
      </div>
    ),
    {
      ...OG_SIZE,
      fonts: font ? [{ name: "Pretendard", data: font, weight: 600, style: "normal" }] : undefined,
      headers: { "Cache-Control": "public, max-age=300, s-maxage=300" },
    },
  );
}

export function siteOgCard() {
  return renderOgCard({ headline: APP_TAGLINE, caption: "별 하나를 띄워 보세요", tone: "site", seed: "site" });
}
