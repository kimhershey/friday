/**
 * @file SpeechEndRow.tsx
 * @description 설정 창의 음성 탭 — 말이 끝났다고 보는 조용함의 길이를 말버릇에 맞춰 옮길지를 켜고 끄는 줄입니다.
 * @module features/settings/components/voice-tab/SpeechEndRow
 */

"use client";

import type { ReactNode } from "react";

import { CheckRow } from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import { useLocale } from "@/i18n/useLocale";

import styles from "./VoiceTab.module.css";

type SpeechEndRowProps = {
  /** 듣기 설정과 그것을 바꾸는 동작. 말 끝의 판단도 호스트 에이전트가 쥐고 있습니다. */
  view: ListeningSettingsView;
};

/**
 * 말 끝 판단을 말버릇에 맞출지의 줄을 그립니다. 바꾸면 바로 저장하고 다음 말부터 따릅니다.
 * @param {SpeechEndRowProps} props - 듣기 설정과 동작
 * @returns {ReactNode} 켜고 끄는 줄과 설명. 호스트 에이전트가 이 기능을 모르면 그리지 않습니다.
 */
export function SpeechEndRow({ view }: SpeechEndRowProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.settings.voice.listening;
  const { settings } = view;
  if (settings === null) {
    return null;
  }

  // 호스트 에이전트가 붙어 있는데 값이 없으면 이 기능이 생기기 전의 것입니다. 줄을 두지 않습니다.
  const isReady = settings.availability === "ready";
  const isSupported = settings.adaptsSpeechEnd !== null;
  if (isReady && !isSupported) {
    return null;
  }

  // 켜 두었으면 지금 얼마나 기다리는지도 보입니다.
  const isOn = settings.adaptsSpeechEnd === true;
  const waited = settings.speechEndSeconds;
  const hasWaited = isReady && isOn && waited !== null;

  return (
    <>
      <CheckRow
        label={labels.adaptsSpeechEnd}
        isChecked={isOn}
        isDisabled={!isReady}
        onChange={(isChecked) => view.change({ adaptsSpeechEnd: isChecked })}
      />
      <p className={styles.hint}>{labels.adaptsSpeechEndHint}</p>
      {hasWaited && (
        <p className={styles.hint} role="status">
          {t("settings.voice.listening.adaptsSpeechEndNow", { seconds: waited.toFixed(1) })}
        </p>
      )}
    </>
  );
}
