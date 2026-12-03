/**
 * @file ScheduleFields.tsx
 * @description 예약 창의 양식 줄 — 종류, 이름, 반복, 요일, 날짜, 시각, 시킬 일과 사람이 없을 때의 동작을 고르는 칸입니다(시안 WSched).
 * @module features/schedule/components/schedule-editor/ScheduleFields
 */

"use client";

import type { ReactNode } from "react";

import {
  CREATABLE_KINDS,
  MISSED_POLICIES,
  REPEATS,
  UNATTENDED_GRADES,
  WEEKDAYS,
  type CreatableKind,
  type MissedPolicy,
  type Repeat,
  type ScheduleDraft,
  type UnattendedGrade,
} from "@/features/schedule/types/schedule";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ScheduleEditor.module.css";

const MAX_TITLE_LENGTH = 100;
const MAX_COMMAND_LENGTH = 1000;

type ScheduleFieldsProps = {
  /** 양식에 적은 값 */
  draft: ScheduleDraft;
  /** 새 예약인지. 새 예약만 종류를 고릅니다. */
  isNew: boolean;
  /** 값의 일부를 바꿉니다. */
  onChange: (patch: Partial<ScheduleDraft>) => void;
  /** 종류를 바꿉니다. 그 종류에 없는 값은 처음 값으로 돌아갑니다. */
  onChangeKind: (kind: CreatableKind) => void;
};

type RowProps = {
  label: string;
  children: ReactNode;
};

/**
 * 이름과 고르는 칸이 나란한 줄 하나를 그립니다.
 * @param {RowProps} props - 이름과 칸
 * @returns {ReactNode} 줄
 */
function Row({ label, children }: RowProps): ReactNode {
  return (
    <label className={styles.row}>
      <span className={styles.rowLabel}>{label}</span>
      {children}
    </label>
  );
}

/**
 * 양식의 줄을 그립니다.
 * @param {ScheduleFieldsProps} props - 값과 바꾸는 함수
 * @returns {ReactNode} 양식의 줄
 */
export function ScheduleFields({
  draft,
  isNew,
  onChange,
  onChangeKind,
}: ScheduleFieldsProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.schedule;
  const fields = labels.editor;

  const isCommand = draft.kind === "command";
  // 전원 예약은 이름과 때만 고칩니다. 그 밖의 종류에는 PC를 깨울지와 놓쳤을 때의 처리가 있습니다.
  const wakingKind = draft.kind === "power" ? null : draft.kind;

  /** 요일 하나를 고르거나 뺍니다. */
  const toggleWeekday = (day: number): void => {
    const isChosen = draft.weekdays.includes(day);
    const weekdays = isChosen
      ? draft.weekdays.filter((item) => item !== day)
      : [...draft.weekdays, day];
    onChange({ weekdays });
  };

  return (
    <div>
      {isNew && (
        <Row label={fields.kind}>
          <select
            className={styles.select}
            value={draft.kind}
            onChange={(event) => onChangeKind(event.target.value as CreatableKind)}
          >
            {CREATABLE_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {labels.kinds[kind]}
              </option>
            ))}
          </select>
        </Row>
      )}
      <label className={styles.row}>
        <span className={styles.shortLabel}>{fields.title}</span>
        <input
          className={styles.wideInput}
          type="text"
          maxLength={MAX_TITLE_LENGTH}
          value={draft.title}
          onChange={(event) => onChange({ title: event.target.value })}
        />
      </label>

      <Row label={fields.repeat}>
        <select
          className={styles.select}
          value={draft.repeat}
          onChange={(event) => onChange({ repeat: event.target.value as Repeat })}
        >
          {REPEATS.map((repeat) => (
            <option key={repeat} value={repeat}>
              {labels.repeats[repeat]}
            </option>
          ))}
        </select>
      </Row>
      {draft.repeat === "weekly" && (
        <div className={styles.row} role="group" aria-label={fields.weekdays}>
          <span className={styles.rowLabel}>{fields.weekdays}</span>
          <span className={styles.weekdays}>
            {WEEKDAYS.map((day) => (
              <label key={day} className={styles.weekday}>
                <input
                  type="checkbox"
                  checked={draft.weekdays.includes(day)}
                  onChange={() => toggleWeekday(day)}
                />
                {labels.weekdayShort[`d${day}` as keyof typeof labels.weekdayShort]}
              </label>
            ))}
          </span>
        </div>
      )}
      {draft.repeat === "once" && (
        <Row label={fields.date}>
          <input
            className={styles.input}
            type="date"
            value={draft.on}
            onChange={(event) => onChange({ on: event.target.value })}
          />
        </Row>
      )}
      <Row label={fields.at}>
        <input
          className={styles.input}
          type="time"
          value={draft.at}
          onChange={(event) => onChange({ at: event.target.value })}
        />
      </Row>

      {isCommand && (
        <label className={styles.row}>
          <span className={styles.shortLabel}>{fields.command}</span>
          <input
            className={styles.wideInput}
            type="text"
            maxLength={MAX_COMMAND_LENGTH}
            value={draft.command}
            onChange={(event) => onChange({ command: event.target.value })}
          />
        </label>
      )}
      <Row label={fields.isEnabled}>
        <input
          className={styles.check}
          type="checkbox"
          checked={draft.isEnabled}
          onChange={(event) => onChange({ isEnabled: event.target.checked })}
        />
      </Row>
      {wakingKind === null && <p className={styles.hint}>{fields.powerNote}</p>}

      {wakingKind !== null && (
        <>
          <Row label={fields.wakesPc[wakingKind]}>
            <input
              className={styles.check}
              type="checkbox"
              checked={draft.wakesPc}
              onChange={(event) => onChange({ wakesPc: event.target.checked })}
            />
          </Row>
          {isCommand && (
            <Row label={fields.shutsDownAfter}>
              <input
                className={styles.check}
                type="checkbox"
                checked={draft.shutsDownAfter}
                onChange={(event) => onChange({ shutsDownAfter: event.target.checked })}
              />
            </Row>
          )}
          <Row label={fields.missedPolicy}>
            <select
              className={styles.select}
              value={draft.missedPolicy}
              onChange={(event) => onChange({ missedPolicy: event.target.value as MissedPolicy })}
            >
              {MISSED_POLICIES.map((policy) => (
                <option key={policy} value={policy}>
                  {fields.missedPolicies[policy]}
                </option>
              ))}
            </select>
          </Row>
        </>
      )}
      {isCommand && (
        <>
          <Row label={fields.unattendedGrade}>
            <select
              className={styles.select}
              value={draft.unattendedGrade}
              onChange={(event) =>
                onChange({ unattendedGrade: Number(event.target.value) as UnattendedGrade })
              }
            >
              {UNATTENDED_GRADES.map((grade) => (
                <option key={grade} value={grade}>
                  {fields.grades[`g${grade}`]}
                </option>
              ))}
            </select>
          </Row>
          <p className={styles.hint}>{fields.gradeNote}</p>
        </>
      )}
    </div>
  );
}
