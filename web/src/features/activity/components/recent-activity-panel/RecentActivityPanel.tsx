/**
 * @file RecentActivityPanel.tsx
 * @description 주 화면(HD-03)의 최근 수행 판 — 오늘 한 일 가운데 가장 새것을 세로줄을 따라 놓인 점과 한 일, 결과, 시각으로 보입니다(시안 3판).
 * @module features/activity/components/recent-activity-panel/RecentActivityPanel
 */

"use client";

import type { ReactNode } from "react";

import { Icon, type IconName } from "@/common/components/icon/Icon";
import { Panel } from "@/common/components/panel/Panel";
import { useRecentActivities } from "@/features/activity/hooks/useRecentActivities";
import {
  activityHeadline,
  formatActivityMinute,
  resultTone,
  type ResultTone,
} from "@/features/activity/lib/activityView";
import type { Activity } from "@/features/activity/types/activity";
import { useLocale } from "@/i18n/useLocale";

import styles from "./RecentActivityPanel.module.css";

const TITLE_ID = "hud-recent-activity-panel-title";

const TONE_CLASSES: Readonly<Record<ResultTone, string>> = {
  ok: styles.ok,
  bad: styles.bad,
  muted: styles.muted,
};

/** 결과마다 점 안에 그리는 아이콘. 색을 못 보아도 모양으로 가려집니다. */
const TONE_ICONS: Readonly<Record<ResultTone, IconName>> = {
  ok: "check",
  bad: "close",
  muted: "stop",
};

/**
 * 최근 수행 판을 그립니다. 결과는 색과 글자로 함께 적습니다.
 * @returns {ReactNode} 최근 수행 판
 */
export function RecentActivityPanel(): ReactNode {
  const { strings, locale } = useLocale();
  const { items, hasFailed } = useRecentActivities();
  const labels = strings.activity;

  /** 결과 칸의 글. 잘 끝난 일은 시안대로 "완료"로 적습니다. */
  const resultLabel = (activity: Activity): string => {
    if (activity.outcome === "succeeded") {
      return labels.recent.done;
    }
    return labels.outcomes[activity.outcome];
  };

  return (
    <Panel
      titleId={TITLE_ID}
      title={labels.recent.title}
      icon="history"
      aside={labels.periods.today}
    >
      {items === null && !hasFailed && <p className={styles.note}>{labels.loading}</p>}
      {items !== null && items.length === 0 && <p className={styles.note}>{labels.recent.empty}</p>}
      {items !== null && items.length > 0 && (
        <ul className={styles.list}>
          {items.map((activity) => {
            const tone = resultTone(activity.outcome);
            return (
              <li key={activity.id} className={styles.row}>
                <span className={`${styles.marker} ${TONE_CLASSES[tone]}`} aria-hidden="true">
                  <Icon name={TONE_ICONS[tone]} size={11} strokeWidth={2.4} />
                </span>
                <span className={styles.headline}>{activityHeadline(activity)}</span>
                <span className={`${styles.result} ${TONE_CLASSES[tone]}`}>
                  {resultLabel(activity)}
                </span>
                <span className={styles.time}>
                  {formatActivityMinute(activity.createdAt, locale)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {hasFailed && (
        <p className={styles.failed} role="status">
          {labels.recent.failed}
        </p>
      )}
    </Panel>
  );
}
