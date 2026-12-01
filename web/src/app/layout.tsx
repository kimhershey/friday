/**
 * @file layout.tsx
 * @description 모든 화면의 바깥 틀 — 문서의 언어와 테마를 정하고 공통 스타일을 불러옵니다.
 * @module app/layout
 */

import type { Metadata } from "next";
import { Suspense, type ReactNode } from "react";

import { AppProviders } from "@/common/components/app-providers/AppProviders";
import { DEFAULT_THEME, THEME_ATTRIBUTE } from "@/common/theme/themes";
import { DEFAULT_LOCALE } from "@/i18n/config";
import { getStrings } from "@/i18n/translate";

import "@/common/styles/tokens.css";
import "./globals.css";

const defaultStrings = getStrings(DEFAULT_LOCALE);

export const metadata: Metadata = {
  title: defaultStrings.app.name,
  description: defaultStrings.app.description,
};

/**
 * 문서의 바깥 틀을 그립니다. 표시 언어는 요청 때 정해지므로 그 부분만 늦게 채웁니다.
 * @param {LayoutProps<"/">} props - 하위 화면
 * @returns {ReactNode} 문서 전체
 */
export default function RootLayout({ children }: LayoutProps<"/">): ReactNode {
  const themeAttribute = { [THEME_ATTRIBUTE]: DEFAULT_THEME };

  return (
    <html lang={DEFAULT_LOCALE} {...themeAttribute}>
      <body>
        <Suspense fallback={null}>
          <AppProviders>{children}</AppProviders>
        </Suspense>
      </body>
    </html>
  );
}
