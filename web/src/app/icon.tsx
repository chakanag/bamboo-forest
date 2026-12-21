import { renderIcon } from "@/lib/icon";

export const contentType = "image/png";

/** /icon/32, /icon/192, /icon/512, /icon/maskable-512 */
export function generateImageMetadata() {
  return [
    { id: "32", size: { width: 32, height: 32 }, contentType },
    { id: "192", size: { width: 192, height: 192 }, contentType },
    { id: "512", size: { width: 512, height: 512 }, contentType },
    { id: "maskable-512", size: { width: 512, height: 512 }, contentType },
  ];
}

export default async function Icon({ id }: { id: Promise<string> | string }) {
  const key = String(await id);
  if (key === "maskable-512") return renderIcon(512, { maskable: true });
  const size = Number(key);
  return renderIcon(Number.isFinite(size) && size > 0 ? size : 192);
}
