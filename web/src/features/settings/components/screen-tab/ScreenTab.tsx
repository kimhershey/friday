/**
 * @file ScreenTab.tsx
 * @description 설정 창의 화면 탭 — 테마를 고릅니다(UI-20, 시안 WSettings).
 * @module features/settings/components/screen-tab/ScreenTab
 */

"use client";

import type { ReactNode } from "react";

import { isThemeChoice, THEME_CHOICES, type ThemeChoice } from "@/common/theme/themes";
import { SelectRow } from "@/features/settings/components/setting-row/SettingRow";
import { useLocale } from "@/i18n/useLocale";

type ScreenTabProps = {
  /** 지금 고른 테마 */
  theme: ThemeChoice;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 테마를 골랐을 때 */
  onChangeTheme: (theme: ThemeChoice) => void;
};

/**
 * 화면 탭을 그립니다.
 * @param {ScreenTabProps} props - 고른 테마, 상태, 고르는 함수
 * @returns {ReactNode} 테마 줄
 */
export function ScreenTab({ theme, isSaving, onChangeTheme }: ScreenTabProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.screen;
  const options = THEME_CHOICES.map((choice) => ({ value: choice, label: labels.themes[choice] }));

  const change = (value: string): void => {
    if (isThemeChoice(value)) {
      onChangeTheme(value);
    }
  };

  return (
    <SelectRow
      label={labels.theme}
      value={theme}
      options={options}
      isDisabled={isSaving}
      onChange={change}
    />
  );
}
