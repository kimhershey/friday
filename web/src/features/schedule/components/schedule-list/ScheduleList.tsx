/**
 * @file ScheduleList.tsx
 * @description 예약 창의 목록 탭 — 다음에 PC를 깨우는 시각, 종류로 거르는 칸, 새 예약 단추, 예약의 줄을 그립니다(시안 WSched).
 * @module features/schedule/components/schedule-list/ScheduleList
 */

"use client";

import { useState, type ReactNode } from "react";

import {
  clockText,
  countByFilter,
  dayMark,
  filterSchedules,
  lastRunNote,
  readMoment,
  wakeProblem,
  wakingSchedule,
} from "@/features/schedule/lib/scheduleView";
import {
  KIND_FILTERS,
  type KindFilter,
  type Schedule,
  type ScheduleBoard,
} from "@/features/schedule/types/schedule";
import type { LocaleStrings, Translate } from "@/i18n/types";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ScheduleList.module.css";

const DETAIL_SEPARATOR = " · ";

type ScheduleListProps = {
  /** 예약 목록 */
  board: ScheduleBoard;
  /** 지금 시각. 오늘과 내일을 가릴 때 씁니다. */
  now: Date;
  /** "새 예약"을 눌렀을 때 */
  onCreate: () => void;
  /** 줄의 "고치기"를 눌렀을 때 */
  onEdit: (scheduleId: string) => void;
};

type Texts = {
  labels: LocaleStrings["schedule"];
  t: Translate;
};

/**
 * 시각을 "내일 07:00" 꼴로 적습니다.
 * @param {string | null} isoTime - ISO 8601 시각
 * @param {Date} now - 지금 시각
 * @param {Texts} texts - 문구
 * @returns {string | null} 날과 시각. 시각이 없으면 null
 */
function whenText(isoTime: string | null, now: Date, { labels, t }: Texts): string | null {
  const moment = readMoment(isoTime);
  if (moment === null) {
    return null;
  }
  const mark = dayMark(moment, now);
  let day: string;
  if (mark.type === "weekday") {
    day = labels.weekdayNames[`d${mark.weekday}` as keyof typeof labels.weekdayNames];
  } else if (mark.type === "date") {
    const month = String(mark.month).padStart(2, "0");
    day = t("schedule.days.date", { month, day: String(mark.day).padStart(2, "0") });
  } else {
    day = labels.days[mark.type];
  }
  return t("schedule.whenAt", { day, time: clockText(moment) });
}

/**
 * 줄의 둘째 줄에 적을 것(종류, 반복, 덧붙임)을 모읍니다.
 * @param {Schedule} schedule - 예약
 * @param {LocaleStrings["schedule"]} labels - 문구
 * @returns {string} " · "으로 이은 글
 */
function detailText(schedule: Schedule, labels: LocaleStrings["schedule"]): string {
  const details = [labels.kinds[schedule.kind], labels.repeats[schedule.when.repeat]];
  if (schedule.kind !== "command") {
    return details.join(DETAIL_SEPARATOR);
  }
  // 명령 예약: 사람이 없을 때의 동작을 덧붙입니다.
  if (schedule.wakesPc) {
    details.push(labels.list.details.wakesPc);
  }
  if (schedule.shutsDownAfter) {
    details.push(labels.list.details.shutsDownAfter);
  }
  if (schedule.unattendedGrade === 1) {
    details.push(labels.list.details.grade1);
  }
  if (schedule.unattendedGrade === 2) {
    details.push(labels.list.details.grade2);
  }
  return details.join(DETAIL_SEPARATOR);
}

/**
 * 목록 탭을 그립니다.
 * @param {ScheduleListProps} props - 목록, 지금 시각, 단추의 동작
 * @returns {ReactNode} 목록 탭의 내용
 */
export function ScheduleList({ board, now, onCreate, onEdit }: ScheduleListProps): ReactNode {
  const { strings, t } = useLocale();
  const [filter, setFilter] = useState<KindFilter>("all");
  const labels = strings.schedule;
  const texts: Texts = { labels, t };

  const counts = countByFilter(board.items);
  const shown = filterSchedules(board.items, filter);
  const waking = wakingSchedule(board);
  const wakeText = whenText(board.nextWakeAt, now, texts);
  const problem = wakeProblem(board);
  const isFull = board.items.length >= board.maxCount;

  return (
    <div>
      <div className={styles.wake}>
        <span>{labels.list.nextWake}</span>
        {wakeText === null && <span className={styles.muted}>{labels.list.noWake}</span>}
        {wakeText !== null && (
          <span className={styles.wakeValue}>
            {wakeText}
            {waking !== null && (
              <span className={styles.wakeTitle}>
                {DETAIL_SEPARATOR}
                {waking.title}
              </span>
            )}
          </span>
        )}
      </div>

      {problem !== null && (
        <p className={styles.wakeProblem} role="status">
          {labels.list.wakeProblems[problem]}
        </p>
      )}

      <div className={styles.toolbar}>
        <select
          className={styles.select}
          aria-label={labels.list.filterLabel}
          value={filter}
          onChange={(event) => setFilter(event.target.value as KindFilter)}
        >
          {KIND_FILTERS.map((item) => (
            <option key={item} value={item}>
              {t(`schedule.list.filters.${item}`, { count: counts[item] })}
            </option>
          ))}
        </select>
        <button type="button" className={styles.primaryButton} disabled={isFull} onClick={onCreate}>
          {labels.list.create}
        </button>
      </div>

      {shown.length === 0 && <p className={styles.empty}>{labels.list.empty}</p>}
      <ul className={styles.rows}>
        {shown.map((schedule) => {
          const note = lastRunNote(schedule.lastRun, now);
          const when = whenText(schedule.nextRunAt, now, texts);
          return (
            <li key={schedule.id} className={styles.row}>
              <span className={when === null ? `${styles.when} ${styles.muted}` : styles.when}>
                {when ?? labels.list.off}
              </span>
              <span className={styles.body}>
                <span className={styles.title}>{schedule.title}</span>
                <span className={styles.detail}>
                  {detailText(schedule, labels)}
                  {note !== null && (
                    <span className={styles.warn}>
                      {DETAIL_SEPARATOR}
                      {labels.list.lastRun[note]}
                    </span>
                  )}
                </span>
              </span>
              <button type="button" className={styles.button} onClick={() => onEdit(schedule.id)}>
                {labels.list.edit}
              </button>
            </li>
          );
        })}
      </ul>
      <p className={styles.note}>{labels.list.note}</p>
    </div>
  );
}
