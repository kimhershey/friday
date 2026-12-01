/**
 * @file next.config.ts
 * @description Next.js 설정 — 캐시 방식과 공통 보안 머리말을 정합니다.
 * @module next.config
 */

import type { NextConfig } from "next";

/** 모든 응답에 붙이는 보안 머리말. 화면을 다른 페이지가 틀에 넣지 못하게 합니다. */
const SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
];

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
};

export default nextConfig;
