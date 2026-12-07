/**
 * @file JobRecord.tsx
 * @description 끝난 작업 하나의 진행 기록 — 단계가 시작된 때, 처리기가 남긴 알림, 끝난 때를 적힌 순서로 그립니다.
 * @module features/jobs/components/job-history/JobRecord
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatMoment } from "@/features/jobs/lib/jobView";
import type { JobDetail, JobEvent } from "@/features/jobs/types/job";
import { useLocale } from "@/i18n/useLocale";

import styles from "./JobHistory.module.css";

type JobRecordProps = {
  /** 작업과 그 진행 기록. 아직 받지 못했으면 null */
  detail: JobDetail | null;
  /** 지금 시각. 오늘이 아닌 기록에는 날짜를 붙입니다. */
  now: Date;
};

/**
 * 작업 하나의 진행 기록을 그립니다.
 * @param {JobRecordProps} props - 진행 기록과 지금 시각
 * @returns {ReactNode} 기록의 줄. 받는 중이거나 기록이 없으면 그 안내
 */
export function JobRecord({ detail, now }: JobRecordProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const labels = strings.jobs;
  if (detail === null) {
    return <p className={styles.recordNote}>{labels.record.loading}</p>;
  }
  if (detail.events.length === 0) {
    return <p className={styles.recordNote}>{labels.record.empty}</p>;
  }

  /** 기록 한 줄의 글: 단계의 이름, 끝난 상태, 또는 처리기가 적은 글 그대로. */
  const textOf = (event: JobEvent): string => {
    if (event.kind === "step") {
      const stepName = pickLabel(labels.steps[detail.job.kind], event.message, event.message);
      return t("jobs.record.step", { step: stepName });
    }
    if (event.kind === "finished") {
      const statusName = pickLabel(labels.statuses, event.message, event.message);
      return t("jobs.record.finished", { status: statusName });
    }
    return event.message;
  };

  return (
    <ol className={styles.record} aria-label={labels.record.title}>
      {detail.events.map((event) => (
        <li key={event.id} className={styles.recordLine}>
          <time className={styles.recordTime} dateTime={event.createdAt}>
            {formatMoment(event.createdAt, now, locale)}
          </time>
          <span>{textOf(event)}</span>
        </li>
      ))}
    </ol>
  );
}
