/**
 * @file JudgeToggle.tsx
 * @description 학습 데이터 창(FW-08)의 채점 모델 스위치 — 평가가 없는 답을 쉬는 시간에 이 PC의 모델로 채점할지 켜고 끕니다(TR-10).
 * @module features/feedback/components/collection-toggle/JudgeToggle
 */

"use client";

import type { ReactNode } from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./CollectionToggle.module.css";

type JudgeToggleProps = {
  /** 지금 채점 모델을 쓰는지 */
  usesJudge: boolean;
  /** 모으기를 꺼 두어 바꿀 수 없는지 */
  isDisabled: boolean;
  onChange: (usesJudge: boolean) => Promise<void>;
};

/**
 * 채점 모델 스위치와 안내 글을 그립니다.
 * @param {JudgeToggleProps} props - 지금 값, 바꿀 수 있는지, 바꾸는 동작
 * @returns {ReactNode} 스위치 한 줄
 */
export function JudgeToggle({ usesJudge, isDisabled, onChange }: JudgeToggleProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.feedback.data.judge;

  return (
    <label className={styles.row}>
      <span className={styles.text}>
        {labels.label}
        <span className={styles.note}>{labels.note}</span>
      </span>
      <input
        type="checkbox"
        role="switch"
        className={styles.toggle}
        checked={usesJudge}
        disabled={isDisabled}
        onChange={(event) => void onChange(event.target.checked)}
      />
    </label>
  );
}
