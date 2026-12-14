/**
 * @file WakeThresholdRow.tsx
 * @description 첫 설정의 호출어 칸에서 말소리 문턱을 바꾸는 줄 — 불러도 알아듣지 못하면 그 자리에서 문턱을 낮춰 보게 합니다(UI-18, UI-06).
 * @module features/first-run/components/wake-threshold-row/WakeThresholdRow
 *
 * 값을 읽고 저장하는 길은 설정 창의 음성 탭과 같습니다(useListeningSettings). 바꾼 값은 호스트 에이전트를
 * 다시 띄우지 않고 다음 소리부터 따릅니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { RangeRow } from "@/features/settings/components/setting-row/SettingRow";
import { useListeningSettings } from "@/features/settings/hooks/useListeningSettings";
import { stepToThreshold, thresholdToStep } from "@/features/settings/lib/listening";
import { useLocale } from "@/i18n/useLocale";

import styles from "./WakeThresholdRow.module.css";

/** 문턱을 보일 때의 소수 자릿수. */
const THRESHOLD_DIGITS = 2;

/**
 * 말소리 문턱의 미는 칸과 설명을 그립니다. 호스트 에이전트가 값을 알려 주지 않으면 그리지 않습니다.
 * @returns {ReactNode} 문턱 줄과 설명. 값을 고를 수 없으면 null
 */
export function WakeThresholdRow(): ReactNode {
  const { strings } = useLocale();
  const view = useListeningSettings();
  const labels = strings.firstRun.audio.wake;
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

  const { speechThresholdRange: range } = settings;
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
      <p className={styles.hint}>{labels.thresholdHint}</p>
    </div>
  );
}
