/**
 * @file types.ts
 * @description 화면 문구 묶음의 모양과 문구 키의 타입입니다. 한국어 문구(ko.ts)가 기준입니다.
 * @module i18n/types
 */

import type { ko } from "@/i18n/locales/ko";

/** 글자 그대로의 타입을 string으로 넓혀, 다른 언어가 같은 키 구조만 따르게 합니다. */
type Widen<T> = {
  readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]>;
};

/** 모든 언어의 문구 묶음이 따라야 하는 모양. */
export type LocaleStrings = Widen<typeof ko>;

/** "hud.system.title"처럼 점으로 이은 문구 키. */
type LeafPaths<T> = {
  [K in keyof T & string]: T[K] extends string ? K : `${K}.${LeafPaths<T[K]>}`;
}[keyof T & string];

export type StringKey = LeafPaths<LocaleStrings>;

/** 문구의 {이름} 자리에 넣을 값. */
export type MessageParams = Readonly<Record<string, string | number>>;

/** 문구 키와 넣을 값을 받아 문장을 만드는 함수. */
export type Translate = (key: StringKey, params?: MessageParams) => string;
