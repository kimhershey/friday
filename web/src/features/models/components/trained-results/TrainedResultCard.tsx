/**
 * @file TrainedResultCard.tsx
 * @description 모델 창(FW-01)의 학습 결과물 하나 — 평가의 상태, 지금 모델과 견준 판정, 평가와 교체 단추를 그립니다.
 * @module features/models/components/trained-results/TrainedResultCard
 */

"use client";

import type { CSSProperties, ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  evalPercent,
  evalStateOf,
  formatCriterion,
  formatPoints,
  formatScore,
  formatSpeed,
  type EvalState,
} from "@/features/models/lib/evalsView";
import type {
  EvalAction,
  EvalCriteria,
  EvalModel,
  ReplaceBlocker,
  ReplaceVerdict,
} from "@/features/models/types/evals";
import { useLocale } from "@/i18n/useLocale";

import styles from "./TrainedResults.module.css";

type TrainedResultCardProps = {
  /** 학습 결과물과 그 평가 */
  model: EvalModel;
  /** 교체를 제안하는 기준 */
  criteria: EvalCriteria;
  /** 지금 쓰는 모델이 있는지(없으면 견줄 수 없습니다) */
  hasBaseline: boolean;
  /** 다른 동작을 처리하는 중이라 단추를 잠글지 */
  isLocked: boolean;
  /** 동작(평가 시작, 평가 멈춤, 교체)을 합니다. */
  onAction: (modelId: string, action: EvalAction) => void;
};

/** 상태마다의 글자색. */
const STATE_CLASSES: Readonly<Record<EvalState, string>> = {
  none: styles.state,
  waiting: `${styles.state} ${styles.stateBusy}`,
  running: `${styles.state} ${styles.stateBusy}`,
  cancelling: `${styles.state} ${styles.stateBusy}`,
  done: `${styles.state} ${styles.stateOk}`,
  failed: `${styles.state} ${styles.stateFailed}`,
};

/**
 * 바뀐 양의 글자색을 고릅니다.
 * @param {number} delta - 바뀐 양
 * @returns {string | undefined} 올랐으면 초록, 내렸으면 주의 색
 */
function changeClass(delta: number): string | undefined {
  if (delta > 0) {
    return styles.up;
  }
  if (delta < 0) {
    return styles.down;
  }
  return undefined;
}

/**
 * 학습 결과물 하나를 그립니다.
 * @param {TrainedResultCardProps} props - 결과물, 기준, 잠금, 동작
 * @returns {ReactNode} 결과물의 줄
 */
export function TrainedResultCard(props: TrainedResultCardProps): ReactNode {
  const { model, criteria, hasBaseline, isLocked, onAction } = props;
  const { strings, t } = useLocale();
  const labels = strings.models.trained;
  const state = evalStateOf(model.run);
  const isBusy = state === "waiting" || state === "running" || state === "cancelling";

  // 상태 글: 돌리는 중이면 진행을 함께 보입니다.
  let stateText: string = labels.states[state];
  if (state === "running") {
    stateText = t("models.trained.states.running", { percent: evalPercent(model.run?.progress ?? null) });
  }
  const barStyle: CSSProperties = { width: `${evalPercent(model.run?.progress ?? null)}%` };

  // 끝난 평가가 있는데 판정이 없으면, 지금 모델의 점수를 기다리는 중입니다.
  const score = model.run?.score ?? null;
  const isWaitingBaseline = state === "done" && model.verdict === null && score !== null;
  const waitingText = hasBaseline ? labels.verdict.waitingBaseline : labels.verdict.noBaseline;
  const startLabel = model.run === null ? labels.actions.start : labels.actions.again;

  return (
    <li className={styles.item}>
      <div className={styles.header}>
        <h3 className={styles.name}>{model.name}</h3>
        <span className={STATE_CLASSES[state]}>{stateText}</span>
      </div>
      {model.baseModel !== null && (
        <p className={styles.source}>{t("models.trained.base", { base: model.baseModel })}</p>
      )}
      {model.datasetVersion !== null && (
        <p className={styles.source}>{t("models.trained.dataset", { version: model.datasetVersion })}</p>
      )}

      {state === "running" && (
        <div className={styles.bar} aria-hidden="true">
          <div className={styles.barFill} style={barStyle} />
        </div>
      )}
      {state === "failed" && (
        <p className={styles.failure} role="alert">
          {pickLabel(labels.failures, model.run?.errorCode ?? "", labels.failures.fallback)}
        </p>
      )}

      {model.verdict !== null && (
        <VerdictRows verdict={model.verdict} tokensPerSecond={model.tokensPerSecond} criteria={criteria} />
      )}
      {isWaitingBaseline && score !== null && (
        <>
          <dl className={styles.rows}>
            <div className={styles.row}>
              <dt className={styles.rowLabel}>{labels.rows.overall}</dt>
              <dd className={styles.rowValue}>{t("models.trained.rows.overallOnly", { after: formatScore(score) })}</dd>
            </div>
          </dl>
          <p className={styles.source}>{waitingText}</p>
        </>
      )}

      <div className={styles.actions}>
        {model.verdict?.recommended === true && (
          <button
            type="button"
            className={styles.primaryButton}
            disabled={isLocked}
            aria-label={t("models.trained.actionLabel", { name: model.name, action: labels.actions.replace })}
            onClick={() => onAction(model.modelId, "replace")}
          >
            {labels.actions.replace}
          </button>
        )}
        {!isBusy && (
          <button
            type="button"
            className={styles.button}
            disabled={isLocked}
            aria-label={t("models.trained.actionLabel", { name: model.name, action: startLabel })}
            onClick={() => onAction(model.modelId, "start")}
          >
            {startLabel}
          </button>
        )}
        {isBusy && (
          <button
            type="button"
            className={styles.button}
            disabled={isLocked || state === "cancelling"}
            aria-label={t("models.trained.actionLabel", { name: model.name, action: labels.actions.cancel })}
            onClick={() => onAction(model.modelId, "cancel")}
          >
            {labels.actions.cancel}
          </button>
        )}
      </div>
    </li>
  );
}

type VerdictRowsProps = {
  verdict: ReplaceVerdict;
  /** 가져올 때 잰 초당 토큰 수 */
  tokensPerSecond: number | null;
  criteria: EvalCriteria;
};

/**
 * 지금 모델과 견준 판정의 줄과 조건 카드를 그립니다.
 * @param {VerdictRowsProps} props - 판정, 속도, 기준
 * @returns {ReactNode} 전체 정답률, 가장 많이 내린 묶음, 속도, 조건 카드
 */
function VerdictRows({ verdict, tokensPerSecond, criteria }: VerdictRowsProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.models.trained;
  const minSpeed = formatSpeed(criteria.minTokensPerSecond);

  // 속도 줄: 잰 값이 없으면 기준만 보입니다.
  let speedText = t("models.trained.rows.speedUnknown", { min: minSpeed });
  if (tokensPerSecond !== null) {
    speedText = t("models.trained.rows.speedValue", { speed: formatSpeed(tokensPerSecond), min: minSpeed });
  }

  // 조건마다의 까닭 글에 기준의 숫자를 끼워 넣습니다.
  const blockerTexts: Readonly<Record<ReplaceBlocker, string>> = {
    sets_differ: labels.blockers.sets_differ,
    gain_too_small: t("models.trained.blockers.gain_too_small", { min: formatCriterion(criteria.minGain) }),
    set_dropped: t("models.trained.blockers.set_dropped", { max: formatCriterion(criteria.maxSetDrop) }),
    too_slow: t("models.trained.blockers.too_slow", { min: minSpeed }),
  };
  const worstSet = verdict.worstSet;
  const hasDrop = worstSet !== null && worstSet.delta < 0;

  return (
    <>
      <dl className={styles.rows}>
        <div className={styles.row}>
          <dt className={styles.rowLabel}>{labels.rows.overall}</dt>
          <dd className={styles.rowValue}>
            {t("models.trained.rows.overallChange", {
              before: formatScore(verdict.before),
              after: formatScore(verdict.after),
            })}{" "}
            <span className={changeClass(verdict.gain)}>
              {t("models.trained.points", { points: formatPoints(verdict.gain) })}
            </span>
          </dd>
        </div>
        <div className={styles.row}>
          <dt className={styles.rowLabel}>{labels.rows.worstSet}</dt>
          <dd className={styles.rowValue}>
            {!hasDrop && labels.rows.noDrop}
            {hasDrop && worstSet !== null && (
              <>
                {pickLabel(labels.sets, worstSet.setId, worstSet.setId)}{" "}
                <span className={styles.down}>
                  {t("models.trained.points", { points: formatPoints(worstSet.delta) })}
                </span>
              </>
            )}
          </dd>
        </div>
        <div className={styles.row}>
          <dt className={styles.rowLabel}>{labels.rows.speed}</dt>
          <dd className={styles.rowValue}>{speedText}</dd>
        </div>
      </dl>

      <div className={styles.card}>
        {verdict.recommended && (
          <>
            <span className={styles.cardOk}>{labels.verdict.ok}</span>{" "}
            <span className={styles.cardNote}>{labels.verdict.okNote}</span>
          </>
        )}
        {!verdict.recommended && (
          <>
            <span className={styles.cardBlocked}>{labels.verdict.blocked}</span>
            <ul className={styles.reasons}>
              {verdict.blockers.map((blocker) => (
                <li key={blocker}>{blockerTexts[blocker]}</li>
              ))}
            </ul>
          </>
        )}
      </div>
    </>
  );
}
