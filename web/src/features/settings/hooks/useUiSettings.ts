/**
 * @file useUiSettings.ts
 * @description 설정 창에서 테마, 표시 언어, 움직임 줄이기를 바꾸는 훅입니다. 저장한 뒤 이 화면에 바로 입힙니다.
 * @module features/settings/hooks/useUiSettings
 */

"use client";

import { useCallback, useState } from "react";

import type { MotionChoice } from "@/common/theme/motion";
import type { ThemeChoice } from "@/common/theme/themes";
import type { UiSettings } from "@/common/theme/uiSettings";
import { useTheme } from "@/common/theme/useTheme";
import { requestSaveUiSettings } from "@/features/settings/services/settingsClient";
import type { LocaleId } from "@/i18n/config";
import { useLocale } from "@/i18n/useLocale";

export type UiSettingsView = {
  /** 지금 고른 테마 */
  theme: ThemeChoice;
  /** 지금의 표시 언어 */
  locale: LocaleId;
  /** 지금 고른 움직임 줄이기 */
  motion: MotionChoice;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 테마를 바꿔 저장합니다. */
  changeTheme: (theme: ThemeChoice) => void;
  /** 표시 언어를 바꿔 저장합니다. */
  changeLocale: (locale: LocaleId) => void;
  /** 움직임 줄이기를 바꿔 저장합니다. */
  changeMotion: (motion: MotionChoice) => void;
};

/**
 * 화면 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {UiSettingsView} 설정, 상태, 동작
 */
export function useUiSettings(): UiSettingsView {
  const { choice, setChoice, motionChoice, setMotionChoice } = useTheme();
  const { locale, setLocale } = useLocale();
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);

  const save = useCallback(
    async (patch: Partial<UiSettings>): Promise<void> => {
      // 저장: 실패하면 화면은 그대로 두고 알립니다.
      setIsSaving(true);
      const result = await requestSaveUiSettings(patch);
      setIsSaving(false);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }

      // 저장된 값을 이 화면에 입힙니다. 다른 창은 상태 스트림으로 받습니다.
      setNoticeCode(null);
      setChoice(result.value.theme);
      setMotionChoice(result.value.motion);
      setLocale(result.value.locale);
    },
    [setChoice, setMotionChoice, setLocale],
  );

  const changeTheme = useCallback((theme: ThemeChoice): void => void save({ theme }), [save]);
  const changeLocale = useCallback((next: LocaleId): void => void save({ locale: next }), [save]);
  const changeMotion = useCallback((motion: MotionChoice): void => void save({ motion }), [save]);

  return {
    theme: choice,
    locale,
    motion: motionChoice,
    isSaving,
    noticeCode,
    changeTheme,
    changeLocale,
    changeMotion,
  };
}
