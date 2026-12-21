/** 앱 아이콘 (홈 화면 추가, 탭 아이콘). 글자 없이 별 하나라 글꼴이 필요 없습니다. */

import { ImageResponse } from "next/og";

/** maskable 아이콘은 가장자리가 잘려도 되도록 별을 더 작게 그립니다. */
export function renderIcon(size: number, { maskable = false } = {}) {
  const star = Math.round(size * (maskable ? 0.36 : 0.5));
  const glow = Math.round(size * (maskable ? 0.62 : 0.86));
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "radial-gradient(circle at 50% 45%, #182050 0%, #070814 70%)",
          borderRadius: maskable ? 0 : Math.round(size * 0.22),
        }}
      >
        <div
          style={{
            position: "absolute",
            width: glow,
            height: glow,
            borderRadius: glow / 2,
            background: "radial-gradient(circle, rgba(255,210,122,0.55) 0%, rgba(255,210,122,0) 70%)",
          }}
        />
        <svg width={star} height={star} viewBox="0 0 100 100">
          <path
            d="M50 4 L61 39 L96 50 L61 61 L50 96 L39 61 L4 50 L39 39 Z"
            fill="#fff4d6"
          />
        </svg>
      </div>
    ),
    { width: size, height: size },
  );
}
