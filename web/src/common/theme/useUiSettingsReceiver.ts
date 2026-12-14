/**
 * @file useUiSettingsReceiver.ts
 * @description 받은 화면 설정(테마, 표시 언어)을 이 화면에 입히는 함수를 돌려주는 훅입니다.
 * @module common/theme/useUiSettingsReceiver
 *
 * 설정 창이 저장한 뒤와, 다른 창에서 바꾼 설정이 상태 스트림으로 왔을 때 씁니다.
 */

"use client";

import { useCallback } from "react";

import { parseUiSettings } from "@/common/theme/uiSettings";
import { useTheme } from "@/common/theme/useTheme";
import { useLocale } from "@/i18n/useLocale";

/**
 * 화면 설정을 받아 테마, 움직임 줄이기, 막의 투명도, 표시 언어를 맞추는 함수를 돌려줍니다. 모양이 다른 값은 버립니다.
 * @returns {(data: unknown) => void} 받은 설정을 입히는 함수
 */
export function useUiSettingsReceiver(): (data: unknown) => void {
  const { setChoice, setMotionChoice, setVeil, setPanelOpacity } = useTheme();
  const { setLocale } = useLocale();

  return useCallback(
    (data: unknown): void => {
      const settings = parseUiSettings(data);
      if (settings === null) {
        return;
      }
      setChoice(settings.theme);
      setMotionChoice(settings.motion);
      setVeil(settings.veil);
      setPanelOpacity(settings.panelOpacity);
      setLocale(settings.locale);
    },
    [setChoice, setMotionChoice, setVeil, setPanelOpacity, setLocale],
  );
}
