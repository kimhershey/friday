/**
 * @file ActivityDetail.tsx
 * @description 고른 활동 기록 한 건의 자세한 내용 — 명령 원문, 요청, 승인, 결과를 보입니다(시안 WActivity의 카드).
 * @module features/activity/components/activity-detail/ActivityDetail
 */

"use client";

import type { ReactNode } from "react";

import {
  approvalWay,
  formatActivityTime,
  formatSeconds,
} from "@/features/activity/lib/activityView";
import type { Activity } from "@/features/activity/types/activity";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ActivityDetail.module.css";

type ActivityDetailProps = {
  /** 자세히 볼 기록 */
  activity: Activity;
};

type DetailRowProps = {
  label: string;
  children: ReactNode;
};

/**
 * 이름과 값이 나란한 줄 하나를 그립니다.
 * @param {DetailRowProps} props - 이름과 값
 * @returns {ReactNode} 줄
 */
function DetailRow({ label, children }: DetailRowProps): ReactNode {
  return (
    <div className={styles.row}>
      <dt className={styles.rowLabel}>{label}</dt>
      <dd className={styles.rowValue}>{children}</dd>
    </div>
  );
}

/**
 * 활동 기록 한 건의 자세한 내용을 그립니다.
 * @param {ActivityDetailProps} props - 기록
 * @returns {ReactNode} 카드
 */
export function ActivityDetail({ activity }: ActivityDetailProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const labels = strings.activity.detail;

  // 시각과 걸린 시간.
  const time = formatActivityTime(activity.createdAt, locale, false);
  let timeLine = time;
  if (activity.durationMs !== null) {
    const seconds = formatSeconds(activity.durationMs, locale);
    timeLine = t("activity.detail.timeWithDuration", { time, seconds });
  }

  // 요청: 요청한 길과, 있으면 사용자가 한 말.
  const channel = strings.approval.channels[activity.requestChannel];
  let requestLine = channel;
  if (activity.requestText !== null) {
    requestLine = t("activity.detail.requestWithText", { channel, text: activity.requestText });
  }

  // 승인과 결과.
  const approvalLine = t("activity.detail.approvalLine", {
    grade: activity.grade,
    way: labels.ways[approvalWay(activity)],
  });
  const result = strings.activity.outcomes[activity.outcome];
  let resultLine = result;
  if (activity.resultSummary !== null) {
    resultLine = t("activity.detail.resultWithSummary", {
      result,
      summary: activity.resultSummary,
    });
  }

  return (
    <section className={styles.card} aria-label={activity.title}>
      <div className={styles.header}>
        <h3 className={styles.title}>{activity.title}</h3>
        <span className={styles.time}>{timeLine}</span>
      </div>
      {activity.detail !== null && <p className={styles.detail}>{activity.detail}</p>}
      <dl className={styles.rows}>
        {activity.target !== null && <DetailRow label={labels.target}>{activity.target}</DetailRow>}
        <DetailRow label={labels.request}>{requestLine}</DetailRow>
        <DetailRow label={labels.approval}>{approvalLine}</DetailRow>
        {activity.gradeReasons.map((reason) => (
          <DetailRow key={reason} label={labels.raised}>
            {reason}
          </DetailRow>
        ))}
        <DetailRow label={labels.result}>{resultLine}</DetailRow>
      </dl>
    </section>
  );
}
