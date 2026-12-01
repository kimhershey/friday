/**
 * @file LocaleProvider.tsx
 * @description 표시 언어와 그 문구를 화면 전체에 내려 줍니다.
 * @module i18n/LocaleProvider
 */

"use client";

import { createContext, useEffect, useMemo, useState, type ReactNode } from "react";

import type { LocaleId } from "@/i18n/config";
import { createTranslate, getStrings } from "@/i18n/translate";
import type { LocaleStrings, Translate } from "@/i18n/types";

export type LocaleContextValue = {
  /** 지금의 표시 언어 */
  locale: LocaleId;
  /** 지금 표시 언어의 문구 묶음 */
  strings: LocaleStrings;
  /** 문구 키와 값을 받아 문장을 만드는 함수 */
  t: Translate;
  /** 표시 언어를 바꿉니다. 저장은 설정 기능이 맡습니다. */
  setLocale: (locale: LocaleId) => void;
};

export const LocaleContext = createContext<LocaleContextValue | null>(null);

type LocaleProviderProps = {
  /** 서버가 정한 처음 표시 언어 */
  initialLocale: LocaleId;
  children: ReactNode;
};

/**
 * 표시 언어와 문구를 하위 컴포넌트에 내려 주고, 문서의 lang 속성을 맞춥니다.
 * @param {LocaleProviderProps} props - 처음 표시 언어와 하위 컴포넌트
 * @returns {ReactNode} 문구를 쓸 수 있게 감싼 하위 컴포넌트
 */
export function LocaleProvider({ initialLocale, children }: LocaleProviderProps): ReactNode {
  const [locale, setLocale] = useState<LocaleId>(initialLocale);

  // 문서의 언어 표시를 지금의 표시 언어에 맞춥니다(화면 낭독기와 줄바꿈 규칙이 따릅니다).
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const value = useMemo<LocaleContextValue>(() => {
    const strings = getStrings(locale);
    return { locale, strings, t: createTranslate(strings), setLocale };
  }, [locale]);

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}
