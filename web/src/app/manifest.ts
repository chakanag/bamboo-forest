import type { MetadataRoute } from "next";

import { APP_NAME, APP_TAGLINE } from "@/lib/site";

/** PWA 기본 정보. 아이콘은 디자인이 정해지면 public/에 넣고 여기에 추가합니다. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: APP_NAME,
    short_name: APP_NAME,
    description: APP_TAGLINE,
    start_url: "/",
    display: "standalone",
    background_color: "#05060f",
    theme_color: "#05060f",
    lang: "ko",
  };
}
