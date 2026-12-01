/**
 * @file ActivityTable.tsx
 * @description 활동 기록의 목록 — 시각, 한 일, 등급, 결과를 줄마다 보이고, 줄을 누르면 그 기록을 고릅니다(시안 WActivity).
 * @module features/activity/components/activity-table/ActivityTable
 */

"use client";

import type { ReactNode } from "react";

import {
  activityHeadline,
  formatActivityTime,
  resultTone,
  wasApproved,
  type ResultTone,
} from "@/features/activity/lib/activityView";
import type { Activity } from "@/features/activity/types/activity";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ActivityTable.module.css";

const TONE_CLASSES: Readonly<Record<ResultTone, string>> = {
  ok: styles.ok,
  bad: styles.bad,
  muted: styles.muted,
};

type ActivityTableProps = {
  /** 보일 기록(새것부터) */
  items: readonly Activity[];
  /** 고른 기록의 번호 */
  selectedId: string | null;
  /** 시각에 날짜도 적을지. 여러 날을 볼 때 켭니다. */
  withDate: boolean;
  /** 줄을 눌렀을 때 */
  onSelect: (activityId: string) => void;
};

/**
 * 활동 기록의 목록을 그립니다.
 * @param {ActivityTableProps} props - 기록, 고른 번호, 날짜 표기, 고르는 함수
 * @returns {ReactNode} 머리 줄과 기록 줄
 */
export function ActivityTable({
  items,
  selectedId,
  withDate,
  onSelect,
}: ActivityTableProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const labels = strings.activity;
  const gridClass = withDate ? `${styles.grid} ${styles.gridWithDate}` : styles.grid;

  /** 결과 칸의 글. 승인을 받고 수행한 기록은 앞에 승인을 붙입니다. */
  const resultLabel = (activity: Activity): string => {
    const result = labels.outcomes[activity.outcome];
    return wasApproved(activity) ? t("activity.approvedResult", { result }) : result;
  };

  return (
    <div className={styles.table}>
      <div className={`${gridClass} ${styles.head}`} aria-hidden="true">
        <span>{labels.columns.time}</span>
        <span>{labels.columns.action}</span>
        <span>{labels.columns.grade}</span>
        <span>{labels.columns.result}</span>
      </div>
      <ul className={styles.list} aria-label={labels.listLabel}>
        {items.map((activity) => {
          const isSelected = activity.id === selectedId;
          const rowClass = isSelected ? `${gridClass} ${styles.row} ${styles.selected}` : `${gridClass} ${styles.row}`;
          return (
            <li key={activity.id}>
              <button
                type="button"
                className={rowClass}
                aria-expanded={isSelected}
                onClick={() => onSelect(activity.id)}
              >
                <span className={styles.time}>
                  {formatActivityTime(activity.createdAt, locale, withDate)}
                </span>
                <span className={styles.action}>{activityHeadline(activity)}</span>
                <span className={styles.number}>{activity.grade}</span>
                <span className={TONE_CLASSES[resultTone(activity.outcome)]}>
                  {resultLabel(activity)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
