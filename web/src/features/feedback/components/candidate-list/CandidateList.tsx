/**
 * @file CandidateList.tsx
 * @description 학습 데이터 창(FW-08)의 후보 탭 — 살펴볼 후보의 카드와 다른 후보의 표를 그립니다(TR-11).
 * @module features/feedback/components/candidate-list/CandidateList
 */

"use client";

import { useState, type ReactNode } from "react";

import { CandidateCard } from "@/features/feedback/components/candidate-list/CandidateCard";
import {
  formatScore,
  isRatedByUser,
  notableSignalsOf,
  pickSample,
  ratingMarkOf,
  scoreToneOf,
} from "@/features/feedback/lib/sampleView";
import type { DecideSample, ScoreTone, TrainingSample } from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./CandidateList.module.css";

/** "신호와 평가" 칸에서 평가와 신호 사이에 두는 표시. */
const SUMMARY_SEPARATOR = " · ";

/** 점수의 색마다 쓰는 스타일. */
const TONE_CLASSES: Readonly<Record<ScoreTone, string>> = {
  high: styles.scoreHigh,
  middle: styles.scoreMiddle,
  low: styles.scoreLow,
};

type CandidateListProps = {
  /** 확인을 기다리는 후보(가장 나중에 바뀐 것부터) */
  items: readonly TrainingSample[];
  onDecide: DecideSample;
};

/**
 * 후보 탭의 내용을 그립니다. 표의 줄을 누르면 그 후보가 카드로 올라옵니다.
 * @param {CandidateListProps} props - 후보와 결정을 내리는 동작
 * @returns {ReactNode} 카드, 다른 후보의 표, 안내 글
 */
export function CandidateList({ items, onDecide }: CandidateListProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.data.candidate;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const focused = pickSample(items, selectedId);

  if (focused === null) {
    return (
      <div>
        <p className={styles.empty}>{labels.empty}</p>
        <p className={styles.note}>{labels.note}</p>
      </div>
    );
  }

  const others = items.filter((item) => item.id !== focused.id);

  /** 표의 "신호와 평가" 칸에 적을 글. 사용자의 평가를 먼저, 눈에 띄는 자동 신호를 뒤에 적습니다. */
  const summaryOf = (item: TrainingSample): string => {
    const parts: string[] = [];
    if (isRatedByUser(item)) {
      parts.push(strings.feedback.data.marks[ratingMarkOf(item)]);
    }
    for (const signal of notableSignalsOf(item)) {
      parts.push(strings.feedback.data.signals[signal]);
    }
    if (parts.length === 0) {
      return strings.feedback.data.marks[ratingMarkOf(item)];
    }
    return parts.join(SUMMARY_SEPARATOR);
  };

  return (
    <div>
      <CandidateCard key={focused.id} sample={focused} onDecide={onDecide} />

      {others.length > 0 && (
        <>
          <div className={`${styles.row} ${styles.head}`} aria-hidden="true">
            <span>{labels.others}</span>
            <span>{labels.rating}</span>
            <span className={styles.scoreCell}>{labels.score}</span>
          </div>
          <ul className={styles.list} aria-label={labels.others}>
            {others.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className={`${styles.row} ${styles.rowButton}`}
                  onClick={() => setSelectedId(item.id)}
                >
                  <span className={styles.rowQuestion}>
                    {t("feedback.data.quoted", { text: item.question })}
                  </span>
                  <span className={styles.rowMark}>{summaryOf(item)}</span>
                  <span className={`${styles.scoreCell} ${TONE_CLASSES[scoreToneOf(item.score)]}`}>
                    {formatScore(item.score)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className={styles.note}>{labels.note}</p>
    </div>
  );
}
