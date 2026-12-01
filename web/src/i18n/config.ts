/**
 * @file config.ts
 * @description 표시 언어의 종류와 기본값을 정합니다.
 * @module i18n/config
 */

/** 지원하는 표시 언어. 공용 설정(FRIDAY_LOCALE)의 값과 같습니다. */
export const LOCALE_IDS = ["ko", "en"] as const;

export type LocaleId = (typeof LOCALE_IDS)[number];

/** 설정이 없거나 알 수 없는 값일 때 쓰는 표시 언어. */
export const DEFAULT_LOCALE: LocaleId = "ko";

/**
 * 값이 지원하는 표시 언어인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 지원하는 표시 언어이면 true
 */
export function isLocaleId(value: unknown): value is LocaleId {
  return LOCALE_IDS.some((localeId) => localeId === value);
}
