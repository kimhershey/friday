/**
 * @file ScreenTab.tsx
 * @description 설정 창의 화면 탭 — 테마(UI-20)와 움직임 줄이기를 고릅니다(시안 WSettings).
 * @module features/settings/components/screen-tab/ScreenTab
 */

"use client";

import type { ReactNode } from "react";

import { isMotionChoice, MOTION_CHOICES, type MotionChoice } from "@/common/theme/motion";
import { isThemeChoice, THEME_CHOICES, type ThemeChoice } from "@/common/theme/themes";
import { SelectRow } from "@/features/settings/components/setting-row/SettingRow";
import { useLocale } from "@/i18n/useLocale";

type ScreenTabProps = {
  /** 지금 고른 테마 */
  theme: ThemeChoice;
  /** 지금 고른 움직임 줄이기 */
  motion: MotionChoice;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 테마를 골랐을 때 */
  onChangeTheme: (theme: ThemeChoice) => void;
  /** 움직임 줄이기를 골랐을 때 */
  onChangeMotion: (motion: MotionChoice) => void;
};

/**
 * 화면 탭을 그립니다.
 * @param {ScreenTabProps} props - 고른 값, 상태, 고르는 함수
 * @returns {ReactNode} 테마 줄과 움직임 줄이기 줄
 */
export function ScreenTab({
  theme,
  motion,
  isSaving,
  onChangeTheme,
  onChangeMotion,
}: ScreenTabProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.screen;
  const themeOptions = THEME_CHOICES.map((choice) => ({
    value: choice,
    label: labels.themes[choice],
  }));
  const motionOptions = MOTION_CHOICES.map((choice) => ({
    value: choice,
    label: labels.motions[choice],
  }));

  const changeTheme = (value: string): void => {
    if (isThemeChoice(value)) {
      onChangeTheme(value);
    }
  };
  const changeMotion = (value: string): void => {
    if (isMotionChoice(value)) {
      onChangeMotion(value);
    }
  };

  return (
    <>
      <SelectRow
        label={labels.theme}
        value={theme}
        options={themeOptions}
        isDisabled={isSaving}
        onChange={changeTheme}
      />
      <SelectRow
        label={labels.motion}
        value={motion}
        options={motionOptions}
        isDisabled={isSaving}
        onChange={changeMotion}
      />
    </>
  );
}
