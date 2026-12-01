/**
 * @file AppProviders.tsx
 * @description 요청 때의 서버 설정(표시 언어)을 읽어 화면 전체에 내려 주는 서버 컴포넌트입니다.
 * @module common/components/app-providers/AppProviders
 */

import { connection } from "next/server";
import type { ReactNode } from "react";

import { LocaleProvider } from "@/i18n/LocaleProvider";
import { getServerLocale } from "@/i18n/server";

type AppProvidersProps = {
  children: ReactNode;
};

/**
 * 표시 언어를 빌드 때가 아니라 요청 때 정해, 설정을 바꾸면 다시 빌드하지 않아도 반영되게 합니다.
 * @param {AppProvidersProps} props - 하위 컴포넌트
 * @returns {Promise<ReactNode>} 표시 언어가 내려진 하위 컴포넌트
 */
export async function AppProviders({ children }: AppProvidersProps): Promise<ReactNode> {
  // 요청이 올 때까지 기다려, 빌드 때의 환경변수가 화면에 굳지 않게 합니다.
  await connection();
  const locale = getServerLocale();

  return <LocaleProvider initialLocale={locale}>{children}</LocaleProvider>;
}
