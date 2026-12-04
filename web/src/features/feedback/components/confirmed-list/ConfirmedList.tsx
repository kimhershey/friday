/**
 * @file ConfirmedList.tsx
 * @description 학습 데이터 창(FW-08)의 확정 탭 — 학습 묶음에 들어갈 표본을 보이고, 잘못 들어간 것을 뺍니다(TR-11).
 * @module features/feedback/components/confirmed-list/ConfirmedList
 */

"use client";

import type { ReactNode } from "react";

import { formatSampleDay } from "@/features/feedback/lib/sampleView";
import type { DecideSample, TrainingSample } from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ConfirmedList.module.css";

type ConfirmedListProps = {
  /** 확정한 표본(가장 나중에 바뀐 것부터) */
  items: readonly TrainingSample[];
  onDecide: DecideSample;
};

/**
 * 확정한 표본의 표를 그립니다.
 * @param {ConfirmedListProps} props - 표본과 결정을 내리는 동작
 * @returns {ReactNode} 표와 안내 글
 */
export function ConfirmedList({ items, onDecide }: ConfirmedListProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.data.confirmed;

  return (
    <div>
      {items.length === 0 && <p className={styles.empty}>{labels.empty}</p>}
      {items.length > 0 && (
        <>
          <div className={`${styles.row} ${styles.head}`} aria-hidden="true">
            <span>{labels.sample}</span>
            <span>{labels.remark}</span>
            <span>{labels.date}</span>
            <span />
          </div>
          <ul className={styles.list} aria-label={labels.sample}>
            {items.map((item) => {
              const hasCorrection = item.correctedText !== null;
              const remark = hasCorrection ? labels.remarks.corrected : labels.remarks.asIs;
              return (
                <li key={item.id} className={styles.row}>
                  <span className={styles.question}>
                    {t("feedback.data.quoted", { text: item.question })}
                  </span>
                  <span className={styles.muted}>{remark}</span>
                  <span className={styles.muted}>{formatSampleDay(item.answeredAt)}</span>
                  <button
                    type="button"
                    className={styles.quietButton}
                    onClick={() => void onDecide(item.id, { status: "excluded" })}
                  >
                    {labels.exclude}
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
      <p className={styles.note}>{labels.note}</p>
    </div>
  );
}
