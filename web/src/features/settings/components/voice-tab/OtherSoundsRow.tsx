/**
 * @file OtherSoundsRow.tsx
 * @description 설정 창의 음성 탭 — 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮출지를 켜고 끄는 줄입니다(VR-17).
 * @module features/settings/components/voice-tab/OtherSoundsRow
 */

"use client";

import type { ReactNode } from "react";

import { CheckRow } from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./VoiceTab.module.css";

type OtherSoundsRowProps = {
  /** 듣기 설정과 그것을 바꾸는 동작. 다른 소리를 낮출지도 호스트 에이전트가 쥐고 있습니다. */
  view: ListeningSettingsView;
};

/**
 * 말하는 동안 다른 소리를 낮출지의 줄을 그립니다. 바꾸면 바로 저장하고 다음 말부터 따릅니다.
 * @param {OtherSoundsRowProps} props - 듣기 설정과 동작
 * @returns {ReactNode} 켜고 끄는 줄과 설명. 이 PC에서 다른 프로그램의 음량을 다룰 수 없으면 그리지 않습니다.
 */
export function OtherSoundsRow({ view }: OtherSoundsRowProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.settings.voice.listening;
  const { settings } = view;
  if (settings === null) {
    return null;
  }

  // 호스트 에이전트가 붙어 있는데 값이 없으면 이 PC에서는 할 수 없는 일입니다. 줄을 두지 않습니다.
  const isReady = settings.availability === "ready";
  const isSupported = settings.lowersOtherSounds !== null;
  if (isReady && !isSupported) {
    return null;
  }

  return (
    <>
      <CheckRow
        label={labels.lowersOtherSounds}
        isChecked={settings.lowersOtherSounds === true}
        isDisabled={!isReady}
        onChange={(isChecked) => view.change({ lowersOtherSounds: isChecked })}
      />
      <p className={styles.hint}>{labels.lowersOtherSoundsHint}</p>
    </>
  );
}
