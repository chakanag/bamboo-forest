/** 서비스 이름과 공유 링크 주소. 이름을 바꿀 때는 여기만 고치면 됩니다. */
export const APP_NAME = "SalStar";
/** 한글 이름. 살별은 혜성을 뜻하는 우리말입니다. */
export const APP_NAME_KO = "살별";
export const APP_TAGLINE = "관심받은 별은 영원히 남고, 잊힌 별은 사라져요";

export function siteUrl(): string {
  const env = process.env.NEXT_PUBLIC_SITE_URL;
  if (typeof window !== "undefined") return env || window.location.origin;
  return env || "http://localhost:3000";
}

export function starUrl(id: string): string {
  return `${siteUrl().replace(/\/+$/, "")}/star/${encodeURIComponent(id)}`;
}
