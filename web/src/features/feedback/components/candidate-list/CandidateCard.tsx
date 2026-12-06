/**
 * @file CandidateCard.tsx
 * @description 학습 데이터 창(FW-08)의 후보 카드 — 질문과 답을 보고 확정, 제외, 평가 문항으로 보내기를 고릅니다(TR-11).
 * @module features/feedback/components/candidate-list/CandidateCard
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { formatToolArguments } from "@/features/feedback/lib/correctedTool";
import {
  formatSampleTime,
  formatScore,
  isRatedByUser,
  ratingMarkOf,
} from "@/features/feedback/lib/sampleView";
import { MAX_CORRECTION_LENGTH, NO_TOOL_NAME } from "@/features/feedback/types/feedback";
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
 * @returns {ReactNode} 질문, 답, 자동 신호와 평가, 고친 답을 적는 칸, 결정 단추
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
  const marks = strings.feedback.data.marks;
  const signals = sample.signals.map((signal) => strings.feedback.data.signals[signal]).join(", ");
  const isUserRated = isRatedByUser(sample);
  // 사용자의 평가가 있으면 평가와 점수를, 없으면 자동 점수와 누가 매겼는지를 적습니다.
  const metaKey = isUserRated ? "feedback.data.candidate.meta" : "feedback.data.candidate.autoMeta";
  const meta = t(metaKey, {
    mark: marks[ratingMarkOf(sample)],
    score: formatScore(sample.score),
  });
  // 사용자의 평가와 자동 점수가 함께 있으면 자동 점수도 따로 적습니다.
  const hasSeparateAutoScore = isUserRated && sample.autoScore !== null;
  const autoMark = sample.autoOrigin === "judge" ? marks.judge : marks.auto;
  // 고친 답과 함께 남긴 올바른 도구 호출(TR-09). 쓰지 않았어야 하는 경우는 문구로 적습니다.
  const toolCall = sample.correctedToolCall;
  let toolLine: string | null = null;
  if (toolCall !== null && toolCall.name === NO_TOOL_NAME) {
    toolLine = labels.correctedToolNone;
  } else if (toolCall !== null) {
    toolLine = `${toolCall.name} ${formatToolArguments(toolCall)}`.trim();
  }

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
      {toolLine !== null && (
        <>
          <p className={styles.caption}>{labels.correctedTool}</p>
          <p className={styles.answer}>{toolLine}</p>
        </>
      )}

      {signals !== "" && (
        <p className={styles.meta}>{t("feedback.data.candidate.signals", { signals })}</p>
      )}
      <p className={styles.meta}>{meta}</p>
      {hasSeparateAutoScore && sample.autoScore !== null && (
        <p className={styles.meta}>
          {t("feedback.data.candidate.autoScore", {
            mark: autoMark,
            score: formatScore(sample.autoScore),
          })}
        </p>
      )}
      {sample.judgeReason !== null && (
        <p className={styles.meta}>
          {t("feedback.data.candidate.judgeReason", { reason: sample.judgeReason })}
        </p>
      )}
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
