/**
 * @file ProcedureRow.tsx
 * @description 작업 창의 "저장된 절차" 탭에 놓이는 줄 — 이름, 단계의 수, 마지막 실행과 펼쳐 보는 단계, 실행과 지우기 단추를 그립니다(시안 WJobs, AG-07).
 * @module features/procedures/components/procedure-list/ProcedureRow
 */

"use client";

import { useState, type ReactNode } from "react";

import { formatMoment } from "@/features/jobs/lib/jobView";
import type { Procedure } from "@/features/procedures/types/procedure";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ProcedureList.module.css";

/** 줄의 단추가 하는 일. */
export type ProcedureRowActions = {
  /** 이 절차를 실행하라고 대화 판에 글로 시킵니다. 없으면 실행 단추를 두지 않습니다. */
  onRun?: (procedure: Procedure) => void;
  /** 이 절차를 지웁니다. */
  onRemove: (procedureId: string) => void;
};

type ProcedureRowProps = {
  /** 저장한 절차 */
  procedure: Procedure;
  /** 지금 시각 */
  now: Date;
  /** 지우는 중이라 단추를 잠글지 */
  isBusy: boolean;
  /** 단추가 하는 일 */
  actions: ProcedureRowActions;
};

/**
 * 저장한 절차 하나의 줄을 그립니다.
 * @param {ProcedureRowProps} props - 절차, 지금 시각, 잠금, 동작
 * @returns {ReactNode} 이름과 요약, 단추, 펼친 단계
 */
export function ProcedureRow({ procedure, now, isBusy, actions }: ProcedureRowProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const [isOpen, setIsOpen] = useState(false);
  const [isRemoving, setIsRemoving] = useState(false);
  const labels = strings.jobs.procedures;
  const stepsId = `procedure-steps-${procedure.id}`;
  const { onRun, onRemove } = actions;

  // 요약: 단계의 수와 마지막 실행. 실행한 적이 없으면 그렇게 적습니다.
  let runText = labels.neverRun;
  if (procedure.lastRunAt !== null) {
    runText = t("jobs.procedures.lastRun", {
      time: formatMoment(procedure.lastRunAt, now, locale),
      count: procedure.runCount,
    });
  }
  const summary = t("jobs.procedures.summaryLine", {
    steps: t("jobs.procedures.stepCount", { count: procedure.steps.length }),
    runs: runText,
  });

  return (
    <li className={styles.item}>
      <div className={styles.row}>
        <div className={styles.heading}>
          <strong className={styles.title}>{procedure.name}</strong>
          <p className={styles.summary}>{summary}</p>
        </div>
        {onRun !== undefined && (
          <button
            type="button"
            className={styles.button}
            disabled={isBusy}
            onClick={() => onRun(procedure)}
          >
            {labels.run}
          </button>
        )}
      </div>

      {/* 단계 보기와 지우기. 지우기는 한 번 더 묻습니다. */}
      {!isRemoving && (
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.linkButton}
            aria-expanded={isOpen}
            aria-controls={stepsId}
            onClick={() => setIsOpen(!isOpen)}
          >
            {isOpen ? labels.hideSteps : labels.showSteps}
          </button>
          <button
            type="button"
            className={styles.linkButton}
            disabled={isBusy}
            onClick={() => setIsRemoving(true)}
          >
            {labels.remove}
          </button>
        </div>
      )}
      {isRemoving && (
        <div className={styles.confirm}>
          <span className={styles.ask}>{labels.removeAsk}</span>
          <button
            type="button"
            className={styles.dangerButton}
            disabled={isBusy}
            onClick={() => onRemove(procedure.id)}
          >
            {labels.removeConfirm}
          </button>
          <button type="button" className={styles.button} onClick={() => setIsRemoving(false)}>
            {labels.cancel}
          </button>
        </div>
      )}

      {isOpen && (
        <ol
          id={stepsId}
          className={styles.steps}
          aria-label={t("jobs.procedures.stepsLabel", { name: procedure.name })}
        >
          {procedure.steps.map((step, index) => (
            <li key={`${index}-${step}`} className={styles.step}>
              {step}
            </li>
          ))}
        </ol>
      )}
    </li>
  );
}
