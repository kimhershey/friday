/**
 * @file themes.ts
 * @description 화면 테마의 종류와 기본값입니다. 색 값은 common/styles/tokens.css에 있습니다.
 * @module common/theme/themes
 */

/** dark는 어두운 주황(기본), light는 밝은 파랑(UI-20). */
export const THEME_IDS = ["dark", "light"] as const;

export type ThemeId = (typeof THEME_IDS)[number];

export const DEFAULT_THEME: ThemeId = "dark";

/** 테마를 적어 두는 <html>의 속성 이름. tokens.css의 선택자와 같아야 합니다. */
export const THEME_ATTRIBUTE = "data-theme";
