/**
 * @file TrainedResultsSection.tsx
 * @description 모델 창(FW-01)의 학습 결과물 탭 — 밖에서 학습해 가져온 모델을 평가하고, 교체하고, 이전 것으로 되돌립니다(TR-04).
 * @module features/models/components/trained-results/TrainedResultsSection
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { TrainedResultCard } from "@/features/models/components/trained-results/TrainedResultCard";
import { ROLLBACK_BUSY_ID, useModelEvals } from "@/features/models/hooks/useModelEvals";
import { evalPercent, evalStateOf, formatScore } from "@/features/models/lib/evalsView";
import type { EvalModel } from "@/features/models/types/evals";
import { useLocale } from "@/i18n/useLocale";

import styles from "./TrainedResults.module.css";

type TrainedResultsSectionProps = {
  /** 자리의 모델이 바뀌었을 때 부르는 함수(등록부를 다시 가져옵니다) */
  onSlotsChanged: () => Promise<void>;
};

/**
 * 학습 결과물 탭을 그립니다.
 * @param {TrainedResultsSectionProps} props - 자리가 바뀌었을 때 부르는 함수
 * @returns {ReactNode} 지금 쓰는 모델, 학습 결과물의 목록, 되돌리기
 */
export function TrainedResultsSection({ onSlotsChanged }: TrainedResultsSectionProps): ReactNode {
  const { strings, t } = useLocale();
  const { board, notice, busyId, run, rollback } = useModelEvals(onSlotsChanged);
  const labels = strings.models.trained;

  if (board === null) {
    // 첫 답이 실패했으면 까닭을, 아니면 가져오는 중임을 보입니다.
    if (notice !== null) {
      return (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.models.notices, notice.code, strings.models.notices.fallback)}
        </p>
      );
    }
    return <p className={styles.muted}>{strings.models.loading}</p>;
  }

  const isLocked = busyId !== null;
  const rollbackNote =
    board.rollback.available && board.rollback.modelName !== null
      ? t("models.trained.rollbackTarget", { name: board.rollback.modelName })
      : labels.rollbackNone;
  const noticeLabels = notice?.isDone === true ? labels.done : strings.models.notices;

  return (
    <div>
      <BaselineLine baseline={board.baseline} />

      {board.candidates.length === 0 && <p className={styles.note}>{labels.empty}</p>}
      <ul className={styles.list}>
        {board.candidates.map((model) => (
          <TrainedResultCard
            key={model.modelId}
            model={model}
            criteria={board.criteria}
            hasBaseline={board.baseline !== null}
            isLocked={isLocked}
            onAction={(modelId, action) => void run(modelId, action)}
          />
        ))}
      </ul>

      <div className={styles.actions}>
        <button
          type="button"
          className={styles.button}
          disabled={isLocked || !board.rollback.available}
          aria-busy={busyId === ROLLBACK_BUSY_ID}
          onClick={() => void rollback()}
        >
          {labels.actions.rollback}
        </button>
        <span className={styles.rollbackNote}>{rollbackNote}</span>
      </div>
      {notice !== null && (
        <p className={notice.isDone ? styles.done : styles.notice} role={notice.isDone ? "status" : "alert"}>
          {pickLabel(noticeLabels, notice.code, strings.models.notices.fallback)}
        </p>
      )}

      <p className={styles.note}>{labels.note}</p>
      <p className={styles.note}>{labels.busyNote}</p>
    </div>
  );
}

type BaselineLineProps = {
  /** 지금 대화에 쓰는 모델. 자리가 비어 있으면 null */
  baseline: EvalModel | null;
};

/**
 * 지금 쓰는 모델과 그 평가의 형편을 한 줄로 그립니다.
 * @param {BaselineLineProps} props - 지금 쓰는 모델
 * @returns {ReactNode} 모델 이름과 전체 정답률 또는 평가의 상태
 */
function BaselineLine({ baseline }: BaselineLineProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.models.trained;

  if (baseline === null) {
    return <p className={styles.muted}>{labels.baseline.none}</p>;
  }

  // 점수가 있으면 점수를, 없으면 평가의 상태를 보입니다.
  const state = evalStateOf(baseline.run);
  let detail: string = labels.states[state];
  if (state === "running") {
    detail = t("models.trained.states.running", { percent: evalPercent(baseline.run?.progress ?? null) });
  }
  const score = baseline.run?.score ?? null;
  if (state === "done" && score !== null) {
    detail = t("models.trained.baseline.score", { score: formatScore(score) });
  }

  return (
    <p className={styles.baseline}>
      <span>
        <span className={styles.muted}>{labels.baseline.label}</span>{" "}
        <span className={styles.baselineName}>{baseline.name}</span>
      </span>
      <span className={styles.muted}>{detail}</span>
    </p>
  );
}
