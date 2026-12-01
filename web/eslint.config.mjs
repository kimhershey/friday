/**
 * @file eslint.config.mjs
 * @description 웹의 lint 설정 — Next.js 기본 규칙에 이 저장소의 구조 규칙을 더합니다.
 * @module eslint.config
 */

import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

/** 화면 문구를 컴포넌트에 직접 적지 못하게 합니다. 문구는 src/i18n/locales에 둡니다. */
const noLiteralUiText = {
  files: ["src/**/*.tsx"],
  rules: {
    "react/jsx-no-literals": ["error", { noStrings: true, ignoreProps: true }],
  },
};

/** common은 여러 feature가 함께 쓰는 코드이므로 feature와 app에 기대지 않습니다. */
const commonLayerBoundary = {
  files: ["src/common/**/*.{ts,tsx}", "src/i18n/**/*.{ts,tsx}"],
  rules: {
    "no-restricted-imports": [
      "error",
      {
        patterns: [
          { group: ["@/features/*", "@/app/*"], message: "common과 i18n은 feature와 app을 import하지 않습니다." },
        ],
      },
    ],
  },
};

/** feature는 app 레이어(페이지, 스타일)에 기대지 않습니다. */
const featureLayerBoundary = {
  files: ["src/features/**/*.{ts,tsx}"],
  rules: {
    "no-restricted-imports": [
      "error",
      {
        patterns: [{ group: ["@/app/*"], message: "feature는 app 레이어를 import하지 않습니다." }],
      },
    ],
  },
};

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  noLiteralUiText,
  commonLayerBoundary,
  featureLayerBoundary,
  globalIgnores([".next/**", "out/**", "build/**", "next-env.d.ts"]),
]);

export default eslintConfig;
