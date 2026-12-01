/**
 * @file themes.ts
 * @description 화면 테마의 종류와 기본값, 설정에서 고른 테마를 실제 테마로 정하는 계산입니다. 색 값은 common/styles/tokens.css에 있습니다.
 * @module common/theme/themes
 */

/** dark는 어두운 주황(기본), light는 밝은 파랑(UI-20). */
export const THEME_IDS = ["dark", "light"] as const;

export type ThemeId = (typeof THEME_IDS)[number];

export const DEFAULT_THEME: ThemeId = "dark";

/** 테마를 적어 두는 <html>의 속성 이름. tokens.css의 선택자와 같아야 합니다. */
export const THEME_ATTRIBUTE = "data-theme";

/** 설정 창에서 고르는 테마. os는 운영체제의 밝기 설정을 따릅니다. */
export const THEME_CHOICES = ["dark", "light", "os"] as const;

export type ThemeChoice = (typeof THEME_CHOICES)[number];

export const DEFAULT_THEME_CHOICE: ThemeChoice = "dark";

/** 운영체제가 밝은 화면을 쓰는지 묻는 미디어 질의. */
export const PREFERS_LIGHT_QUERY = "(prefers-color-scheme: light)";

/**
 * 값이 설정 창에서 고를 수 있는 테마인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 고를 수 있는 테마이면 true
 */
export function isThemeChoice(value: unknown): value is ThemeChoice {
  return THEME_CHOICES.some((choice) => choice === value);
}

/**
 * 고른 테마를 화면에 입힐 테마로 정합니다.
 * @param {ThemeChoice} choice - 설정에서 고른 테마
 * @param {boolean} prefersLight - 운영체제가 밝은 화면을 쓰는지
 * @returns {ThemeId} 화면에 입힐 테마
 */
export function resolveTheme(choice: ThemeChoice, prefersLight: boolean): ThemeId {
  if (choice !== "os") {
    return choice;
  }
  return prefersLight ? "light" : "dark";
}
