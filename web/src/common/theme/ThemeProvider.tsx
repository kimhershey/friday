/**
 * @file ThemeProvider.tsx
 * @description 설정에서 고른 테마를 화면 전체에 입히고, 바꾸는 함수를 내려 줍니다(UI-20).
 * @module common/theme/ThemeProvider
 *
 * 테마는 <html>의 data-theme 속성으로 입힙니다. "운영체제를 따름"을 고르면 운영체제의 밝기 설정이
 * 바뀔 때도 따라 바뀝니다. 저장은 설정 기능이 맡습니다.
 */

"use client";

import { createContext, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  PREFERS_LIGHT_QUERY,
  resolveTheme,
  THEME_ATTRIBUTE,
  type ThemeChoice,
} from "@/common/theme/themes";

export type ThemeContextValue = {
  /** 설정에서 고른 테마 */
  choice: ThemeChoice;
  /** 고른 테마를 바꿉니다. */
  setChoice: (choice: ThemeChoice) => void;
};

export const ThemeContext = createContext<ThemeContextValue | null>(null);

type ThemeProviderProps = {
  /** 서버가 읽어 온 처음 테마 */
  initialChoice: ThemeChoice;
  children: ReactNode;
};

/**
 * 고른 테마를 문서에 입히고 하위 컴포넌트에 내려 줍니다.
 * @param {ThemeProviderProps} props - 처음 테마와 하위 컴포넌트
 * @returns {ReactNode} 테마를 쓸 수 있게 감싼 하위 컴포넌트
 */
export function ThemeProvider({ initialChoice, children }: ThemeProviderProps): ReactNode {
  const [choice, setChoice] = useState<ThemeChoice>(initialChoice);

  // 고른 테마를 문서에 입히고, 운영체제를 따르는 동안에는 그 설정이 바뀌는 것도 듣습니다.
  useEffect(() => {
    const media = window.matchMedia(PREFERS_LIGHT_QUERY);
    const apply = (): void => {
      const theme = resolveTheme(choice, media.matches);
      document.documentElement.setAttribute(THEME_ATTRIBUTE, theme);
    };

    apply();
    if (choice !== "os") {
      return undefined;
    }
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [choice]);

  const value = useMemo<ThemeContextValue>(() => ({ choice, setChoice }), [choice]);

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
