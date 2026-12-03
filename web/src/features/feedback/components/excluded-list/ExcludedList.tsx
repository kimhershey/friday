/**
 * @file ExcludedList.tsx
 * @description 학습 데이터 창(FW-08)의 제외 탭 — 학습 묶음에서 뺀 표본과 까닭을 보이고, 다시 후보로 돌립니다(TR-11).
 * @module features/feedback/components/excluded-list/ExcludedList
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatSampleDay } from "@/features/feedback/lib/sampleView";
import type { DecideSample, TrainingSample } from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ExcludedList.module.css";

type ExcludedListProps = {
  /** 제외했거나 평가 문항으로 보낸 표본(가장 나중에 바뀐 것부터) */
  items: readonly TrainingSample[];
  onDecide: DecideSample;
};

/**
 * 표본이 학습 묶음에서 빠진 까닭의 부호를 고릅니다.
 * @param {TrainingSample} sample - 표본
 * @returns {string} 까닭의 부호. 평가 문항으로 보낸 것은 "eval"
 */
function reasonCodeOf(sample: TrainingSample): string {
  if (sample.status === "eval") {
    return "eval";
  }
  return sample.exclusionReason ?? "";
}

/**
 * 제외한 표본의 목록을 그립니다.
 * @param {ExcludedListProps} props - 표본과 결정을 내리는 동작
 * @returns {ReactNode} 표본마다 까닭과 다시 후보로 돌리는 단추
 */
export function ExcludedList({ items, onDecide }: ExcludedListProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.data.excluded;

  if (items.length === 0) {
    return <p className={styles.empty}>{labels.empty}</p>;
  }

  return (
    <ul className={styles.list}>
      {items.map((item) => {
        const reason = pickLabel(labels.reasons, reasonCodeOf(item), labels.reasons.fallback);
        const caption = t("feedback.data.excluded.caption", {
          reason,
          date: formatSampleDay(item.answeredAt),
        });
        return (
          <li key={item.id} className={styles.row}>
            <span className={styles.text}>
              <span className={styles.question}>
                {t("feedback.data.quoted", { text: item.question })}
              </span>
              <span className={styles.caption}>{caption}</span>
            </span>
            <button
              type="button"
              className={styles.quietButton}
              onClick={() => void onDecide(item.id, { status: "candidate" })}
            >
              {labels.restore}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
