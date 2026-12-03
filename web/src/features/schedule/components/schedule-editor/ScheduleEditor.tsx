/**
 * @file ScheduleEditor.tsx
 * @description 예약 창의 고치기 탭 — 예약 하나를 만들거나 고치고, 지금 한 번 실행하거나 지웁니다(시안 WSched).
 * @module features/schedule/components/schedule-editor/ScheduleEditor
 *
 * 적은 값은 저장을 누를 때까지 이 탭 안에만 둡니다. 종류와 값이 맞는지는 백엔드가 다시 확인합니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { ScheduleFields } from "@/features/schedule/components/schedule-editor/ScheduleFields";
import {
  findProblem,
  newDraft,
  toCreateBody,
  toDraft,
  toUpdateBody,
  withKind,
} from "@/features/schedule/lib/scheduleDraft";
import type {
  CreatableKind,
  DraftProblem,
  Schedule,
  ScheduleDraft,
} from "@/features/schedule/types/schedule";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ScheduleEditor.module.css";

/** 새 예약을 열었을 때 처음 고르는 종류. */
const FIRST_KIND: CreatableKind = "alarm";

export type ScheduleEditorActions = {
  /** 새 예약을 만듭니다. 만들었으면 true */
  onCreate: (body: Record<string, unknown>) => Promise<boolean>;
  /** 예약을 고칩니다. 고쳤으면 true */
  onUpdate: (scheduleId: string, body: Record<string, unknown>) => Promise<boolean>;
  /** 예약을 지웁니다. 지웠으면 true */
  onRemove: (scheduleId: string) => Promise<boolean>;
  /** 명령 예약을 지금 한 번 수행하게 합니다. 받아들였으면 true */
  onRunNow: (scheduleId: string) => Promise<boolean>;
  /** 저장하거나 지운 뒤, 또는 취소했을 때 목록으로 돌아갑니다. */
  onDone: () => void;
};

type ScheduleEditorProps = {
  /** 고칠 예약. 새 예약이면 null */
  schedule: Schedule | null;
  /** 지금 시각. 날짜의 처음 값을 오늘로 채웁니다. */
  now: Date;
  /** 바꾸는 요청을 보내고 있는지 */
  isBusy: boolean;
  /** 저장, 삭제, 지금 실행, 돌아가기 */
  actions: ScheduleEditorActions;
};

/**
 * 고치기 탭을 그립니다.
 * @param {ScheduleEditorProps} props - 고칠 예약, 지금 시각, 상태, 동작
 * @returns {ReactNode} 양식과 단추 줄
 */
export function ScheduleEditor({ schedule, now, isBusy, actions }: ScheduleEditorProps): ReactNode {
  const { strings } = useLocale();
  const [draft, setDraft] = useState<ScheduleDraft>(() =>
    schedule === null ? newDraft(FIRST_KIND, now) : toDraft(schedule, now),
  );
  const [problem, setProblem] = useState<DraftProblem | null>(null);
  const [isRemoving, setIsRemoving] = useState(false);
  const [hasRunStarted, setHasRunStarted] = useState(false);
  const labels = strings.schedule;
  const fields = labels.editor;

  const isNew = schedule === null;
  const canRunNow = schedule !== null && schedule.kind === "command";
  const lastResult = schedule?.lastRun?.resultSummary ?? null;

  const change = (patch: Partial<ScheduleDraft>): void => {
    setDraft((current) => ({ ...current, ...patch }));
    setProblem(null);
  };
  const changeKind = (kind: CreatableKind): void => {
    setDraft((current) => withKind(current, kind));
    setProblem(null);
  };

  /** 빠진 것이 없으면 만들거나 고치고, 됐으면 목록으로 돌아갑니다. */
  const save = async (): Promise<void> => {
    const found = findProblem(draft);
    setProblem(found);
    if (found !== null) {
      return;
    }
    const isSaved =
      schedule === null
        ? await actions.onCreate(toCreateBody(draft))
        : await actions.onUpdate(schedule.id, toUpdateBody(draft));
    if (isSaved) {
      actions.onDone();
    }
  };

  const remove = async (): Promise<void> => {
    if (schedule === null) {
      return;
    }
    const isRemoved = await actions.onRemove(schedule.id);
    if (isRemoved) {
      actions.onDone();
    }
  };

  const runNow = async (): Promise<void> => {
    if (schedule === null) {
      return;
    }
    setHasRunStarted(await actions.onRunNow(schedule.id));
  };

  return (
    <div>
      <div className={styles.heading}>
        <h3 className={styles.name}>{isNew ? labels.tabs.create : schedule.title}</h3>
        <span className={styles.kind}>{labels.kinds[draft.kind]}</span>
      </div>

      <ScheduleFields draft={draft} isNew={isNew} onChange={change} onChangeKind={changeKind} />

      {lastResult !== null && (
        <div className={styles.result}>
          <p className={styles.resultLabel}>{fields.lastResult}</p>
          <p className={styles.resultText}>{lastResult}</p>
        </div>
      )}
      {problem !== null && (
        <p className={styles.problem} role="alert">
          {fields.problems[problem]}
        </p>
      )}
      {hasRunStarted && (
        <p className={styles.hint} role="status">
          {fields.runStarted}
        </p>
      )}

      {!isRemoving && (
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.primaryButton}
            disabled={isBusy}
            onClick={() => void save()}
          >
            {isNew ? fields.create : fields.save}
          </button>
          {canRunNow && (
            <button
              type="button"
              className={styles.button}
              disabled={isBusy}
              onClick={() => void runNow()}
            >
              {fields.runNow}
            </button>
          )}
          <button type="button" className={styles.button} onClick={actions.onDone}>
            {fields.cancel}
          </button>
          <span className={styles.spacer} />
          {!isNew && (
            <button
              type="button"
              className={styles.dangerButton}
              disabled={isBusy}
              onClick={() => setIsRemoving(true)}
            >
              {fields.remove}
            </button>
          )}
        </div>
      )}
      {isRemoving && (
        <div className={styles.actions}>
          <span className={styles.ask}>{fields.removeAsk}</span>
          <span className={styles.spacer} />
          <button
            type="button"
            className={styles.dangerButton}
            disabled={isBusy}
            onClick={() => void remove()}
          >
            {fields.removeConfirm}
          </button>
          <button type="button" className={styles.button} onClick={() => setIsRemoving(false)}>
            {fields.cancel}
          </button>
        </div>
      )}
    </div>
  );
}
