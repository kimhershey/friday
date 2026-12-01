/**
 * @file vitest.config.mts
 * @description 웹의 단위 테스트 설정 — `@/` 경로와 서버 전용 표시를 테스트에서 쓸 수 있게 합니다.
 * @module vitest.config
 */

import path from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

const WEB_DIR = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@": path.join(WEB_DIR, "src"),
      // "server-only"는 브라우저 묶음에 들어가면 오류를 내는 표시입니다. 테스트에서는 빈 모듈로 바꿉니다.
      "server-only": path.join(WEB_DIR, "test", "serverOnlyStub.ts"),
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
