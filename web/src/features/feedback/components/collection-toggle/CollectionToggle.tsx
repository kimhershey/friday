/**
 * @file CollectionToggle.tsx
 * @description 학습 데이터 창(FW-08)의 맨 위 스위치 — 대화와 피드백 모으기를 켜고 끕니다(TR-13).
 * @module features/feedback/components/collection-toggle/CollectionToggle
 */

"use client";

import type { ReactNode } from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./CollectionToggle.module.css";

type CollectionToggleProps = {
  /** 지금 모으는 중인지 */
  isCollecting: boolean;
  onChange: (isCollecting: boolean) => Promise<void>;
};

/**
 * 모으기 스위치와 안내 글을 그립니다.
 * @param {CollectionToggleProps} props - 지금 값과 바꾸는 동작
 * @returns {ReactNode} 스위치 한 줄
 */
export function CollectionToggle({ isCollecting, onChange }: CollectionToggleProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.feedback.data.collection;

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
        checked={isCollecting}
        onChange={(event) => void onChange(event.target.checked)}
      />
    </label>
  );
}
