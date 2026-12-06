/**
 * @file ProcedureList.tsx
 * @description 작업 창의 "저장된 절차" 탭의 내용 — 이름을 붙여 저장한 절차의 목록과, 이름으로 부르는 법의 안내를 그립니다(시안 WJobs, AG-07).
 * @module features/procedures/components/procedure-list/ProcedureList
 *
 * 절차를 저장하고 고치는 것은 말이나 글로 시켜서 합니다. 이 탭은 저장된 것을 보이고, 실행을 시키고, 지웁니다.
 */

"use client";

import type { ReactNode } from "react";

import {
  ProcedureRow,
  type ProcedureRowActions,
} from "@/features/procedures/components/procedure-list/ProcedureRow";
import type { ProceduresView } from "@/features/procedures/hooks/useProcedures";
import type { Procedure } from "@/features/procedures/types/procedure";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ProcedureList.module.css";

type ProcedureListProps = {
  /** 저장한 절차의 목록과 지우는 동작 */
  view: ProceduresView;
  /** 지금 시각 */
  now: Date;
  /** 대화 판에 글로 시킵니다. 대화 판이 없는 곳(보조 모니터의 판)에서는 비웁니다. */
  onAsk?: (text: string) => void;
};

/**
 * 저장한 절차의 목록을 그립니다.
 * @param {ProcedureListProps} props - 목록, 지금 시각, 대화 판에 시키는 동작
 * @returns {ReactNode} 절차의 줄과 안내
 */
export function ProcedureList({ view, now, onAsk }: ProcedureListProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.jobs.procedures;
  const { board, busyId, remove } = view;

  if (board === null) {
    return null;
  }
  const items = board.items;
  if (items.length === 0) {
    return <p className={styles.muted}>{labels.empty}</p>;
  }

  // 실행 단추는 대화 판에 "저장된 절차 '이름' 실행해 줘"라고 적어 보냅니다.
  const actions: ProcedureRowActions = { onRemove: remove };
  if (onAsk !== undefined) {
    actions.onRun = (procedure: Procedure): void => {
      onAsk(t("jobs.procedures.runCommand", { name: procedure.name }));
    };
  }

  return (
    <>
      <ul className={styles.list}>
        {items.map((procedure) => (
          <ProcedureRow
            key={procedure.id}
            procedure={procedure}
            now={now}
            isBusy={busyId === procedure.id}
            actions={actions}
          />
        ))}
      </ul>
      <p className={styles.note}>{t("jobs.procedures.hint", { name: items[0].name })}</p>
    </>
  );
}
