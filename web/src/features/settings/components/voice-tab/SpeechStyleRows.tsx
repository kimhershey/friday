/**
 * @file SpeechStyleRows.tsx
 * @description 설정 창의 음성 탭 — 프라이데이가 말하는 속도와 음량을 고르는 두 줄(VR-14)과, 글로 물은 답도 읽을지를 켜는 줄(VR-20)입니다.
 * @module features/settings/components/voice-tab/SpeechStyleRows
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  CheckRow,
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import { useVoiceOutput } from "@/features/settings/hooks/useVoiceOutput";
import { toVolumePercent } from "@/features/settings/lib/voiceOutput";
import {
  NORMAL_SPEECH_LEVEL,
  SPEECH_SPEED_LEVELS,
  SPEECH_VOLUME_LEVELS,
} from "@/features/settings/types/voiceOutput";
import { useLocale } from "@/i18n/useLocale";

import styles from "./VoiceTab.module.css";

type SpeechStyleRowsProps = {
  /** 음량 줄과 글로 물은 답의 줄 사이에 넣을 줄 */
  children?: ReactNode;
};

/**
 * 말하는 속도와 음량의 줄을 그립니다. 고르면 바로 저장하고 다음 문장부터 따릅니다.
 * @param {SpeechStyleRowsProps} props - 사이에 넣을 줄
 * @returns {ReactNode} 속도 줄, 음량 줄, 글로 물은 답도 읽을지의 줄과 설명. 값을 받기 전에는 오류 안내만 그립니다.
 */
export function SpeechStyleRows({ children }: SpeechStyleRowsProps): ReactNode {
  const { strings, t } = useLocale();
  const view = useVoiceOutput();
  const labels = strings.settings.voice;
  const notices = strings.settings.quietHours.notices;
  const { settings } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(notices, view.noticeCode, notices.fallback)}
    </p>
  );
  if (settings === null) {
    return notice;
  }

  /** 단계의 이름을 만듭니다. 처음 값에는 보통이라고 덧붙입니다. */
  const nameLevel = (level: number, text: string): string => {
    if (level !== NORMAL_SPEECH_LEVEL) {
      return text;
    }
    return t("settings.voice.normalLevel", { level: text });
  };
  const speedOptions: SelectOption[] = SPEECH_SPEED_LEVELS.map((level) => ({
    value: String(level),
    label: nameLevel(level, t("settings.voice.speedLevel", { value: level })),
  }));
  const volumeOptions: SelectOption[] = SPEECH_VOLUME_LEVELS.map((level) => ({
    value: String(level),
    label: nameLevel(level, t("settings.voice.volumeLevel", { value: toVolumePercent(level) })),
  }));

  return (
    <>
      <SelectRow
        label={labels.speechSpeed}
        value={String(settings.speed)}
        options={speedOptions}
        isDisabled={false}
        onChange={(value) => view.change({ speed: Number(value) })}
      />
      <SelectRow
        label={labels.speechVolume}
        value={String(settings.volume)}
        options={volumeOptions}
        isDisabled={false}
        onChange={(value) => view.change({ volume: Number(value) })}
      />
      <p className={styles.hint}>{labels.speechStyleHint}</p>
      {children}
      <CheckRow
        label={labels.readsTypedAnswers}
        isChecked={settings.readsTypedAnswers}
        isDisabled={false}
        onChange={(isChecked) => view.change({ readsTypedAnswers: isChecked })}
      />
      <p className={styles.hint}>{labels.readsTypedAnswersHint}</p>
      {notice}
    </>
  );
}
