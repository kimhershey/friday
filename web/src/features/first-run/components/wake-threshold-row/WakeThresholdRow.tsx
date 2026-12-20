/**
 * @file WakeThresholdRow.tsx
 * @description 첫 설정의 호출어 칸에서 말소리 문턱과 호출어 일치를 바꾸는 줄 — 불러도 알아듣지 못하면 그 자리에서 문턱을 낮추거나 일치를 너그럽게 바꿔 보게 합니다(UI-18, UI-06).
 * @module features/first-run/components/wake-threshold-row/WakeThresholdRow
 *
 * 값을 읽고 저장하는 길은 설정 창의 음성 탭과 같습니다(useListeningSettings). 호출어 칸이 호출어 준비 상태도
 * 같은 값에서 읽으므로 듣기 설정은 그 칸이 읽어 넘겨줍니다. 바꾼 값은 호스트 에이전트를 다시 띄우지 않고
 * 다음 소리부터 따릅니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import {
  RangeRow,
  SelectRow,
  type SelectOption,
} from "@/features/settings/components/setting-row/SettingRow";
import type { ListeningSettingsView } from "@/features/settings/hooks/useListeningSettings";
import { isWakeMatch, stepToThreshold, thresholdToStep } from "@/features/settings/lib/listening";
import { WAKE_MATCHES } from "@/features/settings/types/listening";
import { useLocale } from "@/i18n/useLocale";

import styles from "./WakeThresholdRow.module.css";

/** 문턱을 보일 때의 소수 자릿수. */
const THRESHOLD_DIGITS = 2;

type WakeThresholdRowProps = {
  /** 듣기 설정과 그것을 바꾸는 동작 */
  view: ListeningSettingsView;
};

/**
 * 말소리 문턱의 미는 칸, 호출어 일치의 고르는 칸, 설명을 그립니다. 호스트 에이전트가 값을 알려 주지 않으면 그리지 않습니다.
 * @param {WakeThresholdRowProps} props - 듣기 설정과 동작
 * @returns {ReactNode} 문턱 줄, 일치 줄과 설명. 값을 고를 수 없으면 null
 */
export function WakeThresholdRow({ view }: WakeThresholdRowProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.firstRun.audio.wake;
  const listeningLabels = strings.settings.voice.listening;
  // 미는 동안의 눈금. 손을 떼면 저장하고 비웁니다.
  const [previewStep, setPreviewStep] = useState<number | null>(null);

  // 호스트 에이전트가 붙어 값을 알려 줄 때만 고를 수 있습니다.
  const { settings } = view;
  if (settings === null || settings.availability !== "ready") {
    return null;
  }
  const threshold = settings.speechThreshold;
  if (threshold === null) {
    return null;
  }

  /** 손을 뗀 문턱을 저장합니다. 그대로면 보내지 않습니다. */
  const commit = (step: number): void => {
    setPreviewStep(null);
    const chosen = stepToThreshold(step);
    if (chosen === threshold) {
      return;
    }
    view.change({ speechThreshold: chosen });
  };

  /** 고른 호출어 일치를 저장합니다. */
  const changeMatch = (value: string): void => {
    if (isWakeMatch(value)) {
      view.change({ wakeMatch: value });
    }
  };

  const matchOptions: SelectOption[] = WAKE_MATCHES.map((level) => ({
    value: level,
    label: listeningLabels.matchLevels[level],
  }));
  const { speechThresholdRange: range, wakeMatch } = settings;
  const step = previewStep ?? thresholdToStep(threshold);
  const valueText = stepToThreshold(step).toFixed(THRESHOLD_DIGITS);

  return (
    <div className={styles.block}>
      <RangeRow
        label={labels.threshold}
        valueText={valueText}
        value={step}
        range={{ min: thresholdToStep(range.min), max: thresholdToStep(range.max) }}
        onPreview={setPreviewStep}
        onCommit={commit}
      />
      {wakeMatch !== null && (
        <SelectRow
          label={listeningLabels.wakeMatch}
          value={wakeMatch}
          options={matchOptions}
          isDisabled={false}
          onChange={changeMatch}
        />
      )}
      <p className={styles.hint}>{labels.thresholdHint}</p>
    </div>
  );
}
