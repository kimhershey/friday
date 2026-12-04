/**
 * @file CandidateCard.tsx
 * @description 학습 데이터 창(FW-08)의 후보 카드 — 질문과 답을 보고 확정, 제외, 평가 문항으로 보내기를 고릅니다(TR-11).
 * @module features/feedback/components/candidate-list/CandidateCard
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { formatSampleTime, formatScore, ratingMarkOf } from "@/features/feedback/lib/sampleView";
import { MAX_CORRECTION_LENGTH } from "@/features/feedback/types/feedback";
import type {
  DecideSample,
  SampleStatus,
  TrainingSample,
} from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./CandidateList.module.css";

const CORRECTION_ROWS = 2;

type CandidateCardProps = {
  sample: TrainingSample;
  onDecide: DecideSample;
};

/**
 * 후보 하나를 살펴보는 카드를 그립니다.
 * @param {CandidateCardProps} props - 표본과 결정을 내리는 동작
 * @returns {ReactNode} 질문, 답, 평가, 고친 답을 적는 칸, 결정 단추
 */
export function CandidateCard({ sample, onDecide }: CandidateCardProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.feedback.data.candidate;
  const inputId = useId();
  const [text, setText] = useState("");
  const [isBusy, setIsBusy] = useState(false);

  const trimmed = text.trim();
  const hasDraft = trimmed !== "";
  // 점수가 낮은 답은 고친 답을 적어야 학습 묶음이나 평가 문항으로 옮길 수 있습니다.
  const canKeep = (sample.canConfirm || hasDraft) && !isBusy;
  const reasons = sample.reasonTags.map((tag) => strings.feedback.reasons[tag]).join(", ");
  const meta = t("feedback.data.candidate.meta", {
    mark: strings.feedback.data.marks[ratingMarkOf(sample)],
    score: formatScore(sample.score),
  });

  /** 고른 상태로 옮깁니다. 고친 답을 적었으면 함께 보냅니다. */
  const decide = async (status: SampleStatus, takesCorrection: boolean): Promise<void> => {
    setIsBusy(true);
    const correctedText = takesCorrection && hasDraft ? trimmed : undefined;
    await onDecide(sample.id, { status, correctedText });
    setIsBusy(false);
  };

  return (
    <div className={styles.card}>
      <div className={styles.cardHead}>
        <h3 className={styles.question}>
          {t("feedback.data.quoted", { text: sample.question })}
        </h3>
        <span className={styles.time}>{formatSampleTime(sample.answeredAt)}</span>
      </div>

      <p className={styles.caption}>{labels.answer}</p>
      <p className={styles.answer}>{sample.answer}</p>
      {sample.correctedText !== null && (
        <>
          <p className={styles.caption}>{labels.corrected}</p>
          <p className={styles.answer}>{sample.correctedText}</p>
        </>
      )}

      <p className={styles.meta}>{meta}</p>
      {reasons !== "" && (
        <p className={styles.meta}>{t("feedback.data.candidate.reasons", { reasons })}</p>
      )}
      {sample.needsReview && <p className={styles.hint}>{labels.needsReview}</p>}
      {!sample.canConfirm && <p className={styles.hint}>{labels.needsCorrection}</p>}

      <label className={styles.visuallyHidden} htmlFor={inputId}>
        {labels.correctionLabel}
      </label>
      <textarea
        id={inputId}
        className={styles.input}
        value={text}
        rows={CORRECTION_ROWS}
        maxLength={MAX_CORRECTION_LENGTH}
        placeholder={labels.correctionPlaceholder}
        onChange={(event) => setText(event.target.value)}
      />

      <div className={styles.actions}>
        <button
          type="button"
          className={styles.primaryButton}
          disabled={!canKeep}
          onClick={() => void decide("confirmed", true)}
        >
          {labels.actions.confirm}
        </button>
        <button
          type="button"
          className={styles.button}
          disabled={isBusy}
          onClick={() => void decide("excluded", false)}
        >
          {labels.actions.exclude}
        </button>
        <button
          type="button"
          className={styles.quietButton}
          disabled={!canKeep}
          onClick={() => void decide("eval", true)}
        >
          {labels.actions.toEval}
        </button>
      </div>
    </div>
  );
}
