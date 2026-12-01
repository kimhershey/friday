/**
 * @file translate.ts
 * @description 문구 키로 문장을 찾고 {이름} 자리에 값을 넣습니다.
 * @module i18n/translate
 */

import { DEFAULT_LOCALE, type LocaleId } from "@/i18n/config";
import { en } from "@/i18n/locales/en";
import { ko } from "@/i18n/locales/ko";
import type { LocaleStrings, MessageParams, StringKey, Translate } from "@/i18n/types";

const STRINGS_BY_LOCALE: Readonly<Record<LocaleId, LocaleStrings>> = { ko, en };

const PLACEHOLDER_PATTERN = /\{(\w+)\}/g;

/**
 * 표시 언어의 문구 묶음을 돌려줍니다.
 * @param {LocaleId} locale - 표시 언어
 * @returns {LocaleStrings} 그 언어의 문구 묶음
 */
export function getStrings(locale: LocaleId): LocaleStrings {
  return STRINGS_BY_LOCALE[locale] ?? STRINGS_BY_LOCALE[DEFAULT_LOCALE];
}

/**
 * 문구의 {이름} 자리에 값을 넣습니다. 값이 없는 자리는 그대로 둡니다.
 * @param {string} template - {이름} 자리가 있는 문구
 * @param {MessageParams} [params] - 자리에 넣을 값
 * @returns {string} 값이 들어간 문장
 */
export function formatMessage(template: string, params?: MessageParams): string {
  if (params === undefined) {
    return template;
  }
  return template.replace(PLACEHOLDER_PATTERN, (placeholder, name: string) => {
    const value = params[name];
    if (value === undefined) {
      return placeholder;
    }
    return String(value);
  });
}

/**
 * 점으로 이은 키로 문구를 찾습니다.
 * @param {LocaleStrings} strings - 문구 묶음
 * @param {StringKey} key - "hud.system.title" 같은 문구 키
 * @returns {string} 찾은 문구. 없으면 키를 그대로 돌려줍니다.
 */
function lookup(strings: LocaleStrings, key: StringKey): string {
  let current: unknown = strings;
  for (const segment of key.split(".")) {
    if (typeof current !== "object" || current === null) {
      return key;
    }
    current = (current as Record<string, unknown>)[segment];
  }
  if (typeof current !== "string") {
    return key;
  }
  return current;
}

/**
 * 문구 묶음에 묶인 번역 함수를 만듭니다.
 * @param {LocaleStrings} strings - 문구 묶음
 * @returns {Translate} 키와 값을 받아 문장을 만드는 함수
 */
export function createTranslate(strings: LocaleStrings): Translate {
  return (key, params) => formatMessage(lookup(strings, key), params);
}
