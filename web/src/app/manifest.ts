import type { MetadataRoute } from "next";

import { APP_NAME, APP_NAME_KO, APP_TAGLINE } from "@/lib/site";

/** PWA 정보: 홈 화면에 추가하면 앱처럼 열립니다. 아이콘은 app/icon.tsx가 그립니다. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: `${APP_NAME} ${APP_NAME_KO}`,
    short_name: APP_NAME,
    description: APP_TAGLINE,
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#05060f",
    theme_color: "#05060f",
    lang: "ko",
    categories: ["social"],
    icons: [
      { src: "/icon/192", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon/512", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icon/maskable-512", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    shortcuts: [
      { name: "별자리", url: "/constellation", description: "영원히 남은 별 보기" },
    ],
  };
}
