/**
 * @file useUiSettings.ts
 * @description 설정 창에서 테마, 표시 언어, 움직임 줄이기, 막의 투명도, 판의 바탕 진하기를 바꾸는 훅입니다. 저장한 뒤 이 화면에 바로 입힙니다.
 * @module features/settings/hooks/useUiSettings
 */

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { MotionChoice } from "@/common/theme/motion";
import { effectivePanelOpacity } from "@/common/theme/panelOpacity";
import type { ThemeChoice } from "@/common/theme/themes";
import type { UiSettingsPatch } from "@/common/theme/uiSettings";
import { useTheme } from "@/common/theme/useTheme";
import type { VeilMode, VeilTransparency } from "@/common/theme/veil";
import { requestSaveUiSettings } from "@/features/settings/services/settingsClient";
import type { PanelOpacityControl } from "@/features/settings/types/panelOpacity";
import type { VeilControl } from "@/features/settings/types/veil";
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
  /** 막의 투명도와 그것을 바꾸는 동작 */
  veil: VeilControl;
  /** 판의 바탕 진하기와 그것을 바꾸는 동작 */
  panelOpacity: PanelOpacityControl;
};

/**
 * 화면 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {UiSettingsView} 설정, 상태, 동작
 */
export function useUiSettings(): UiSettingsView {
  const themeView = useTheme();
  const { choice, setChoice, motionChoice, setMotionChoice, veil, setVeil } = themeView;
  const { theme, panelOpacity, setPanelOpacity } = themeView;
  const { locale, setLocale } = useLocale();
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  // 마지막으로 저장된 막의 투명도. 저장하지 못하면 이 값으로 되돌립니다.
  const savedVeilRef = useRef<VeilTransparency>(veil);
  // 입혀 보기만 하고 아직 저장이 끝나지 않은 값이 화면에 있는지.
  const isVeilDirtyRef = useRef(false);
  // 끝나기를 기다리는 저장의 수.
  const pendingVeilSavesRef = useRef(0);
  // 마지막으로 저장된 판의 바탕 진하기. 저장하지 못하면 이 값으로 되돌립니다.
  const savedPanelOpacityRef = useRef<number | null>(panelOpacity);
  // 입혀 보기만 하고 아직 저장이 끝나지 않은 판의 바탕 진하기가 화면에 있는지.
  const isPanelOpacityDirtyRef = useRef(false);
  // 가장 나중에 보낸 저장의 차례. 앞서 보낸 저장의 답이 늦게 와도 화면을 덮지 않게 합니다.
  const panelOpacitySaveRef = useRef(0);

  const save = useCallback(
    async (patch: UiSettingsPatch): Promise<void> => {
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
      setVeil(result.value.veil);
      setLocale(result.value.locale);
      if (!isPanelOpacityDirtyRef.current) {
        setPanelOpacity(result.value.panelOpacity);
      }
    },
    [setChoice, setMotionChoice, setVeil, setPanelOpacity, setLocale],
  );

  const changeTheme = useCallback((theme: ThemeChoice): void => void save({ theme }), [save]);
  const changeLocale = useCallback((next: LocaleId): void => void save({ locale: next }), [save]);
  const changeMotion = useCallback((motion: MotionChoice): void => void save({ motion }), [save]);

  // 저장된 값을 따라 적습니다. 미는 동안과 저장을 기다리는 동안에는 입혀 본 값이라 적지 않습니다.
  useEffect(() => {
    if (!isVeilDirtyRef.current) {
      savedVeilRef.current = veil;
    }
  }, [veil]);

  const previewVeil = useCallback(
    (mode: VeilMode, percent: number): void => {
      isVeilDirtyRef.current = true;
      setVeil({ ...veil, [mode]: percent });
    },
    [veil, setVeil],
  );

  const commitVeil = useCallback(
    async (mode: VeilMode, percent: number): Promise<void> => {
      // 저장된 값과 같으면 저장할 것이 없습니다.
      if (savedVeilRef.current[mode] === percent) {
        isVeilDirtyRef.current = pendingVeilSavesRef.current > 0;
        return;
      }

      // 저장: 다른 줄을 막지 않도록 저장하는 중의 표시는 켜지 않습니다.
      pendingVeilSavesRef.current += 1;
      const result = await requestSaveUiSettings({ veil: { [mode]: percent } });
      pendingVeilSavesRef.current -= 1;
      if (result.ok) {
        savedVeilRef.current = result.value.veil;
        setNoticeCode(null);
      } else {
        setNoticeCode(result.code);
      }

      // 이어서 민 것이 아직 저장을 기다리면 화면은 그대로 둡니다. 다 끝났으면 저장된 값으로 맞춥니다(실패했으면 되돌아감).
      if (pendingVeilSavesRef.current > 0) {
        return;
      }
      isVeilDirtyRef.current = false;
      setVeil(savedVeilRef.current);
    },
    [setVeil],
  );

  const veilControl = useMemo<VeilControl>(
    () => ({
      value: veil,
      preview: previewVeil,
      commit: (mode, percent) => void commitVeil(mode, percent),
    }),
    [veil, previewVeil, commitVeil],
  );

  // 저장된 값을 따라 적습니다. 미는 동안과 저장을 기다리는 동안에는 입혀 본 값이라 적지 않습니다.
  useEffect(() => {
    if (!isPanelOpacityDirtyRef.current) {
      savedPanelOpacityRef.current = panelOpacity;
    }
  }, [panelOpacity]);

  const previewPanelOpacity = useCallback(
    (percent: number): void => {
      isPanelOpacityDirtyRef.current = true;
      setPanelOpacity(percent);
    },
    [setPanelOpacity],
  );

  const commitPanelOpacity = useCallback(
    async (percent: number): Promise<void> => {
      // 저장된 값과 같으면 저장할 것이 없습니다.
      if (savedPanelOpacityRef.current === percent) {
        isPanelOpacityDirtyRef.current = false;
        return;
      }
      // 저장: 다른 줄을 막지 않도록 저장하는 중의 표시는 켜지 않습니다.
      panelOpacitySaveRef.current += 1;
      const saveId = panelOpacitySaveRef.current;
      const result = await requestSaveUiSettings({ panelOpacity: percent });
      if (result.ok) {
        savedPanelOpacityRef.current = result.value.panelOpacity;
        setNoticeCode(null);
      } else {
        setNoticeCode(result.code);
      }
      // 이어서 민 것이 아직 저장을 기다리면 화면은 그대로 둡니다. 마지막 저장이면 저장된 값으로 맞춥니다(실패했으면 되돌아감).
      if (saveId !== panelOpacitySaveRef.current) {
        return;
      }
      isPanelOpacityDirtyRef.current = false;
      setPanelOpacity(savedPanelOpacityRef.current);
    },
    [setPanelOpacity],
  );

  const panelOpacityControl = useMemo<PanelOpacityControl>(
    () => ({
      value: effectivePanelOpacity(panelOpacity, theme),
      preview: previewPanelOpacity,
      commit: (percent) => void commitPanelOpacity(percent),
    }),
    [panelOpacity, theme, previewPanelOpacity, commitPanelOpacity],
  );

  return {
    theme: choice,
    locale,
    motion: motionChoice,
    isSaving,
    noticeCode,
    changeTheme,
    changeLocale,
    changeMotion,
    veil: veilControl,
    panelOpacity: panelOpacityControl,
  };
}
