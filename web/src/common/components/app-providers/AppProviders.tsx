/**
 * @file AppProviders.tsx
 * @description 요청 때의 화면 설정(테마, 표시 언어)을 읽어 화면 전체에 내려 주는 서버 컴포넌트입니다.
 * @module common/components/app-providers/AppProviders
 */

import { connection } from "next/server";
import type { ReactNode } from "react";

import { readInitialUiSettings } from "@/common/server/uiSettings";
import { ThemeProvider } from "@/common/theme/ThemeProvider";
import { LocaleProvider } from "@/i18n/LocaleProvider";

type AppProvidersProps = {
  children: ReactNode;
};

/**
 * 테마와 표시 언어를 빌드 때가 아니라 요청 때 정해, 설정 창에서 바꾼 값이 다음에 열 때도 쓰이게 합니다.
 * @param {AppProvidersProps} props - 하위 컴포넌트
 * @returns {Promise<ReactNode>} 테마와 표시 언어가 내려진 하위 컴포넌트
 */
export async function AppProviders({ children }: AppProvidersProps): Promise<ReactNode> {
  // 요청이 올 때까지 기다려, 빌드 때의 환경변수가 화면에 굳지 않게 합니다.
  await connection();
  const settings = await readInitialUiSettings();

  return (
    <ThemeProvider
      initialChoice={settings.theme}
      initialMotionChoice={settings.motion}
      initialVeil={settings.veil}
      initialPanelOpacity={settings.panelOpacity}
    >
      <LocaleProvider initialLocale={settings.locale}>{children}</LocaleProvider>
    </ThemeProvider>
  );
}
