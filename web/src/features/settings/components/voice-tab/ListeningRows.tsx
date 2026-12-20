/**
 * @file ListeningRows.tsx
 * @description 설정 창의 음성 탭 — 말소리 문턱(호출어 감도), 호출어 일치, 대답한 뒤 이어서 듣는 시간을 고르는 줄입니다(UI-06). 호출어 모델을 준비하는 중이거나 읽지 못했으면 그렇다고 알립니다.
 * @module features/settings/components/voice-tab/ListeningRows
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  RangeRow,
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import {
  followUpOptions,
  isWakeMatch,
  stepToThreshold,
  thresholdToStep,
  wakeReadinessToShow,
} from "@/features/settings/lib/listening";
import { WAKE_MATCHES } from "@/features/settings/types/listening";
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
  // 미는 동안의 눈금. 손을 떼면 저장하고 비웁니다.
  const [previewStep, setPreviewStep] = useState<number | null>(null);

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

  let matchOptions: SelectOption[] = [unknownOption];
  let followUpChoices: SelectOption[] = [unknownOption];
  if (isReady) {
    matchOptions = WAKE_MATCHES.map((level) => ({
      value: level,
      label: labels.matchLevels[level],
    }));
    followUpChoices = followUpOptions(settings.followUpChoices, settings.followUpSeconds).map(
      (seconds) => ({
        value: String(seconds),
        label:
          seconds === 0 ? labels.followUpOff : t("settings.voice.listening.seconds", { seconds }),
      }),
    );
  }
  const matchValue = isReady ? (settings.wakeMatch ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;
  const followUpValue = isReady ? String(settings.followUpSeconds ?? UNKNOWN_VALUE) : UNKNOWN_VALUE;
  const threshold = isReady ? settings.speechThreshold : null;

  /** 고른 호출어 일치를 저장합니다. */
  const changeMatch = (value: string): void => {
    if (isWakeMatch(value)) {
      view.change({ wakeMatch: value });
    }
  };

  /** 손을 뗀 문턱을 저장합니다. 그대로면 보내지 않습니다. */
  const commitThreshold = (step: number): void => {
    setPreviewStep(null);
    const chosen = stepToThreshold(step);
    if (threshold === null || chosen === threshold) {
      return;
    }
    view.change({ speechThreshold: chosen });
  };

  /** 문턱 옆에 보이는 글. 세 단계의 감도와 같으면 그 이름을 붙입니다. */
  const thresholdText = (step: number): string => {
    const value = stepToThreshold(step).toFixed(2);
    const preset = previewStep === null ? settings.wakeSensitivity : null;
    return preset === null
      ? value
      : t("settings.voice.listening.thresholdPreset", {
          value,
          preset: labels.sensitivityLevels[preset],
        });
  };

  // 호출어 모델을 내려받는 중이거나 읽지 못했으면 불러도 알아듣지 못합니다. 그 까닭을 알립니다.
  const readiness = wakeReadinessToShow(settings);
  const readinessClass = readiness === "failed" ? styles.problem : styles.hint;

  const { speechThresholdRange: range } = settings;
  const thresholdRow =
    threshold === null ? (
      <SelectRow
        label={labels.speechThreshold}
        value={UNKNOWN_VALUE}
        options={[unknownOption]}
        isDisabled
        onChange={() => undefined}
      />
    ) : (
      <RangeRow
        label={labels.speechThreshold}
        valueText={thresholdText(previewStep ?? thresholdToStep(threshold))}
        value={previewStep ?? thresholdToStep(threshold)}
        range={{ min: thresholdToStep(range.min), max: thresholdToStep(range.max) }}
        onPreview={setPreviewStep}
        onCommit={commitThreshold}
      />
    );

  return (
    <>
      {thresholdRow}
      <SelectRow
        label={labels.wakeMatch}
        value={matchValue}
        options={matchOptions}
        isDisabled={!isReady}
        onChange={changeMatch}
      />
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
