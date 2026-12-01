/**
 * @file useLocale.ts
 * @description 클라이언트 컴포넌트가 표시 언어와 문구를 쓰는 훅입니다.
 * @module i18n/useLocale
 */

"use client";

import { useContext } from "react";

import { LocaleContext, type LocaleContextValue } from "@/i18n/LocaleProvider";

/**
 * 지금의 표시 언어, 문구 묶음(strings), 번역 함수(t)를 돌려줍니다.
 * @returns {LocaleContextValue} 표시 언어와 문구
 * @throws {Error} LocaleProvider 밖에서 불렀을 때
 */
export function useLocale(): LocaleContextValue {
  const value = useContext(LocaleContext);
  if (value === null) {
    throw new Error("useLocale must be used inside LocaleProvider");
  }
  return value;
}
