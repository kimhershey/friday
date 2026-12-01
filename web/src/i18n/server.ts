/**
 * @file server.ts
 * @description 서버 컴포넌트와 API가 표시 언어와 문구를 참조하는 방법입니다.
 * @module i18n/server
 */

import "server-only";

import { readEnv } from "@/common/server/env";
import { DEFAULT_LOCALE, isLocaleId, type LocaleId } from "@/i18n/config";
import { getStrings } from "@/i18n/translate";
import type { LocaleStrings } from "@/i18n/types";

const LOCALE_VARIABLE = "FRIDAY_LOCALE";

/**
 * 서버 설정(FRIDAY_LOCALE)에서 표시 언어를 읽습니다.
 * @returns {LocaleId} 설정된 표시 언어. 없거나 모르는 값이면 기본 언어
 */
export function getServerLocale(): LocaleId {
  const configured = readEnv(LOCALE_VARIABLE);
  if (isLocaleId(configured)) {
    return configured;
  }
  return DEFAULT_LOCALE;
}

/**
 * 서버 설정의 표시 언어에 맞는 문구 묶음을 돌려줍니다. API의 오류 문장에 씁니다.
 * @returns {LocaleStrings} 서버 표시 언어의 문구 묶음
 */
export function getServerStrings(): LocaleStrings {
  return getStrings(getServerLocale());
}
