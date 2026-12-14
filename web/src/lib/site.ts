/** 서비스 이름과 공유 링크 주소. 이름이 정해지면 여기만 바꾸면 됩니다. */
export const APP_NAME = "대나무숲";
export const APP_TAGLINE = "관심받은 별은 영원히 남고, 잊힌 별은 사라져요";

export function siteUrl(): string {
  const env = process.env.NEXT_PUBLIC_SITE_URL;
  if (typeof window !== "undefined") return env || window.location.origin;
  return env || "http://localhost:3000";
}

export function starUrl(id: string): string {
  return `${siteUrl().replace(/\/+$/, "")}/star/${encodeURIComponent(id)}`;
}
