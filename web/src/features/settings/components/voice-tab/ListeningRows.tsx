/**
 * @file ListeningRows.tsx
 * @description 설정 창의 음성 탭 — 호출어 감도와, 대답한 뒤 이어서 듣는 시간을 고르는 두 줄입니다(UI-06).
 * @module features/settings/components/voice-tab/ListeningRows
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import { followUpOptions, isWakeSensitivity } from "@/features/settings/lib/listening";
import { WAKE_SENSITIVITIES } from "@/features/settings/types/listening";
import { useLocale } from "@/i18n/useLocale";

import styles from "./VoiceTab.module.css";

/** 값을 볼 수 없을 때 고르는 칸에 놓는 빈 값. */
const UNKNOWN_VALUE = "";

type ListeningRowsProps = {
  /** 듣기 설정과 그것을 바꾸는 동작 */
  view: ListeningSettingsView;
};

/**
 * 호출어 감도와 이어서 듣는 시간의 줄을 그립니다. 고르면 바로 저장하고, 호스트 에이전트를 다시 띄우지 않고 따릅니다.
 * @param {ListeningRowsProps} props - 듣기 설정과 동작
 * @returns {ReactNode} 감도 줄, 시간 줄과 설명. 값을 받기 전에는 오류 안내만 그립니다.
 */
export function ListeningRows({ view }: ListeningRowsProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.settings.voice.listening;
  const { settings } = view;

  const notice = view.noticeCode !== null && (
    <p className={styles.problem} role="alert">
      {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
    </p>
  );
  if (settings === null) {
    return notice;
  }

  // 호스트 에이전트가 값을 알려 줄 때만 고를 수 있습니다. 아니면 "확인 안 됨" 하나만 놓습니다.
  const isReady = settings.availability === "ready";
  const unknownOption: SelectOption = { value: UNKNOWN_VALUE, label: labels.unknown };

  let sensitivityOptions: SelectOption[] = [unknownOption];
  let followUpChoices: SelectOption[] = [unknownOption];
  if (isReady) {
    sensitivityOptions = WAKE_SENSITIVITIES.map((level) => ({
      value: level,
      label: labels.sensitivityLevels[level],
    }));
    followUpChoices = followUpOptions(settings.followUpChoices, settings.followUpSeconds).map(
      (seconds) => ({
        value: String(seconds),
        label:
          seconds === 0 ? labels.followUpOff : t("settings.voice.listening.seconds", { seconds }),
      }),
    );
  }
  const sensitivityValue = isReady ? (settings.wakeSensitivity ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;
  const followUpValue = isReady ? String(settings.followUpSeconds ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;

  /** 고른 감도를 저장합니다. */
  const changeSensitivity = (value: string): void => {
    if (isWakeSensitivity(value)) {
      view.change({ wakeSensitivity: value });
    }
  };

  return (
    <>
      <SelectRow
        label={labels.wakeSensitivity}
        value={sensitivityValue}
        options={sensitivityOptions}
        isDisabled={!isReady}
        onChange={changeSensitivity}
      />
      <SelectRow
        label={labels.followUp}
        value={followUpValue}
        options={followUpChoices}
        isDisabled={!isReady}
        onChange={(value) => view.change({ followUpSeconds: Number(value) })}
      />
      <p className={styles.hint}>{labels.hint}</p>
      {notice}
    </>
  );
}
