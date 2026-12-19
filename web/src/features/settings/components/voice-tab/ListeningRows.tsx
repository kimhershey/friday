/**
 * @file ListeningRows.tsx
 * @description 설정 창의 음성 탭 — 말소리 문턱(호출어 감도), 호출어 일치, 대답한 뒤 이어서 듣는 시간을 고르는 줄입니다(UI-06). 호출어 모델을 준비하는 중이면 그렇다고 알립니다.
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
import { followUpOptions, wakeReadinessToShow } from "@/features/settings/lib/listening";
import { useLocale } from "@/i18n/useLocale";

import styles from "./VoiceTab.module.css";
import { WakeTuningRows } from "./WakeTuningRows";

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

  let followUpChoices: SelectOption[] = [unknownOption];
  if (isReady) {
    followUpChoices = followUpOptions(settings.followUpChoices, settings.followUpSeconds).map(
      (seconds) => ({
        value: String(seconds),
        label:
          seconds === 0 ? labels.followUpOff : t("settings.voice.listening.seconds", { seconds }),
      }),
    );
  }
  const followUpValue = isReady ? String(settings.followUpSeconds ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;

  // 호출어 모델을 내려받는 중이거나 읽지 못했으면 불러도 알아듣지 못합니다. 그 까닭을 알립니다.
  const readiness = wakeReadinessToShow(settings);
  const readinessClass = readiness === "failed" ? styles.problem : styles.hint;

  return (
    <>
      <WakeTuningRows view={view} />
      <SelectRow
        label={labels.followUp}
        value={followUpValue}
        options={followUpChoices}
        isDisabled={!isReady}
        onChange={(value) => view.change({ followUpSeconds: Number(value) })}
      />
      {readiness !== null && (
        <p className={readinessClass} role="status">
          {labels.readiness[readiness]}
        </p>
      )}
      <p className={styles.hint}>{labels.hint}</p>
      {notice}
    </>
  );
}
