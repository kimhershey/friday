/**
 * @file useTheme.ts
 * @description 고른 테마와 그것을 바꾸는 함수를 꺼내는 훅입니다.
 * @module common/theme/useTheme
 */

"use client";

import { useContext } from "react";

import { ThemeContext, type ThemeContextValue } from "@/common/theme/ThemeProvider";

/**
 * 고른 테마와 그것을 바꾸는 함수를 돌려줍니다.
 * @returns {ThemeContextValue} 고른 테마와 바꾸는 함수
 * @throws {Error} ThemeProvider 밖에서 불렀을 때
 */
export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  if (value === null) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return value;
}
