import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // 도커 이미지를 만들 때만 standalone 묶음을 씁니다 (web/Dockerfile이 NEXT_OUTPUT=standalone으로 빌드).
  // 평소 `npm run build && npm start`는 그대로 동작합니다.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  poweredByHeader: false,
  // 미리보기 이미지가 서버에서 읽는 한글 글꼴을 배포 묶음에 넣습니다.
  outputFileTracingIncludes: {
    "/**": ["./node_modules/pretendard-std/dist/public/static/PretendardStd-SemiBold.otf"],
  },
  async headers() {
    return [
      {
        // 서비스 워커는 늘 새로 확인해야 바뀐 내용이 바로 퍼집니다.
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
          { key: "Content-Type", value: "application/javascript; charset=utf-8" },
        ],
      },
    ];
  },
};

export default nextConfig;
