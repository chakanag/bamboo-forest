import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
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
