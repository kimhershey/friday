/**
 * @file translate.test.ts
 * @description 문구 찾기와 값 넣기, 그리고 언어 사이의 키 구조가 같은지 확인합니다.
 * @module i18n/translate.test
 */

import { describe, expect, it } from "vitest";

import { LOCALE_IDS, isLocaleId } from "@/i18n/config";
import { createTranslate, formatMessage, getStrings } from "@/i18n/translate";

/**
 * 문구 묶음의 모든 키를 점으로 이어 모읍니다.
 * @param {unknown} node - 문구 묶음 또는 그 안의 한 부분
 * @param {string} prefix - 지금까지의 키
 * @returns {string[]} 정렬한 키 목록
 */
function collectKeys(node: unknown, prefix = ""): string[] {
  if (typeof node !== "object" || node === null) {
    return [prefix];
  }
  return Object.entries(node)
    .flatMap(([key, child]) => collectKeys(child, prefix === "" ? key : `${prefix}.${key}`))
    .sort();
}

describe("문구 묶음", () => {
  it("모든 언어가 같은 키 구조를 가진다", () => {
    const koreanKeys = collectKeys(getStrings("ko"));

    for (const localeId of LOCALE_IDS) {
      expect(collectKeys(getStrings(localeId))).toEqual(koreanKeys);
    }
  });

  it("빈 문구가 없다", () => {
    for (const localeId of LOCALE_IDS) {
      const translate = createTranslate(getStrings(localeId));
      for (const key of collectKeys(getStrings(localeId))) {
        expect(translate(key as Parameters<typeof translate>[0]).trim()).not.toBe("");
      }
    }
  });
});

describe("createTranslate", () => {
  it("키로 문구를 찾고 값을 넣는다", () => {
    const t = createTranslate(getStrings("ko"));

    expect(t("hud.system.title")).toBe("시스템");
    expect(t("hud.system.summary.allOk", { count: 4 })).toBe("4종 정상");
  });

  it("언어마다 다른 문구를 준다", () => {
    const t = createTranslate(getStrings("en"));

    expect(t("hud.system.summary.allOk", { count: 4 })).toBe("4 OK");
  });
});

describe("formatMessage", () => {
  it("값이 없는 자리는 그대로 둔다", () => {
    expect(formatMessage("{count}종 {state}", { count: 2 })).toBe("2종 {state}");
    expect(formatMessage("{count}종")).toBe("{count}종");
  });
});

describe("isLocaleId", () => {
  it("지원하는 표시 언어만 받는다", () => {
    expect(isLocaleId("ko")).toBe(true);
    expect(isLocaleId("en")).toBe(true);
    expect(isLocaleId("ja")).toBe(false);
    expect(isLocaleId(undefined)).toBe(false);
  });
});
