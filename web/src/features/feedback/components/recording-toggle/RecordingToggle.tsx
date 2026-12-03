/**
 * @file RecordingToggle.tsx
 * @description 대화 판의 머리 줄 단추 — 이 대화를 기록하지 않는 대화로 정하거나 되돌립니다(TR-13).
 * @module features/feedback/components/recording-toggle/RecordingToggle
 */

"use client";

import type { ReactNode } from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./RecordingToggle.module.css";

type RecordingToggleProps = {
  /** 이 대화를 학습 데이터로 모아도 되는지 */
  isRecorded: boolean;
  /** 모아도 되는지를 바꿉니다. */
  onChange: (isRecorded: boolean) => Promise<void>;
};

/**
 * "기록 안 함" 단추를 그립니다. 눌려 있으면 기록하지 않는 대화입니다.
 * @param {RecordingToggleProps} props - 지금 값과 바꾸는 함수
 * @returns {ReactNode} 단추
 */
export function RecordingToggle({ isRecorded, onChange }: RecordingToggleProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.feedback.recording;

  return (
    <button
      type="button"
      className={styles.toggle}
      aria-pressed={!isRecorded}
      title={labels.hint}
      onClick={() => void onChange(!isRecorded)}
    >
      {labels.off}
    </button>
  );
}
