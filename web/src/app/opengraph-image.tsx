import { APP_NAME } from "@/lib/site";
import { OG_CONTENT_TYPE, OG_SIZE, siteOgCard } from "@/lib/og";

export const size = OG_SIZE;
export const contentType = OG_CONTENT_TYPE;
export const alt = APP_NAME;

export default function SiteOgImage() {
  return siteOgCard();
}
