/**
 * @file FinishedJobRow.tsx
 * @description 작업 창의 끝난 작업 탭에 놓이는 줄 — 끝난 때, 걸린 시간, 결과, 실패한 이유와 펼쳐 보는 진행 기록을 그립니다(시안 WJobs).
 * @module features/jobs/components/job-history/FinishedJobRow
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { JobRecord } from "@/features/jobs/components/job-history/JobRecord";
import {
  elapsedSeconds,
  formatDuration,
  formatMoment,
  relatedWindowOf,
} from "@/features/jobs/lib/jobView";
import type { Job, JobDetail, JobRelatedWindow } from "@/features/jobs/types/job";
import { useLocale } from "@/i18n/useLocale";

import styles from "./JobHistory.module.css";

/** 펼친 줄에 보일 것: 진행 기록과 그것을 여닫는 동작. */
export type JobRowRecord = {
  /** 이 줄의 진행 기록이 펼쳐져 있는지 */
  isOpen: boolean;
  /** 받은 진행 기록. 아직이면 null */
  detail: JobDetail | null;
  /** 진행 기록을 펼치거나 접습니다. */
  onToggle: (jobId: string) => void;
};

type FinishedJobRowProps = {
  /** 끝난 작업 */
  job: Job;
  /** 지금 시각 */
  now: Date;
  /** 진행 기록과 그것을 여닫는 동작 */
  record: JobRowRecord;
  /** 그 작업을 만든 기능 창을 엽니다. 없으면 여는 단추를 두지 않습니다. */
  onOpenRelated?: (window: JobRelatedWindow) => void;
};

const STATUS_CLASS_BY_STATUS: Readonly<Record<string, string>> = {
  succeeded: styles.statusOk,
  failed: styles.statusFailed,
  cancelled: styles.statusMuted,
};

/**
 * 끝난 작업 하나의 줄을 그립니다.
 * @param {FinishedJobRowProps} props - 작업, 지금 시각, 진행 기록, 동작
 * @returns {ReactNode} 제목과 결과, 실패한 이유, 단추, 펼친 진행 기록
 */
export function FinishedJobRow({
  job,
  now,
  record,
  onOpenRelated,
}: FinishedJobRowProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const labels = strings.jobs;
  const relatedWindow = relatedWindowOf(job.kind);
  const recordId = `job-record-${job.id}`;

  // 끝난 때와 걸린 시간. 시작하기 전에 취소된 작업은 걸린 시간이 없습니다.
  const finishedText = formatMoment(job.finishedAt ?? job.createdAt, now, locale);
  const elapsed = elapsedSeconds(job, now);
  let timeLine = finishedText;
  if (elapsed !== null) {
    timeLine = t("jobs.finishedLine", { time: finishedText, duration: formatDuration(elapsed) });
  }

  // 실패한 이유: 아는 부호는 풀어 적고, 모르는 부호는 부호를 그대로 보입니다.
  let failureLine: string | null = null;
  if (job.status === "failed" && job.errorCode !== null) {
    const unknown = t("jobs.errors.unknown", { code: job.errorCode });
    failureLine = pickLabel(labels.errors, job.errorCode, unknown);
  }

  return (
    <li className={styles.item}>
      <div className={styles.row}>
        <strong className={styles.title}>{labels.kinds[job.kind]}</strong>
        <span className={STATUS_CLASS_BY_STATUS[job.status] ?? styles.statusMuted}>
          {labels.statuses[job.status]}
        </span>
      </div>
      <p className={styles.time}>{timeLine}</p>
      {failureLine !== null && <p className={styles.failure}>{failureLine}</p>}
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.linkButton}
          aria-expanded={record.isOpen}
          aria-controls={recordId}
          onClick={() => record.onToggle(job.id)}
        >
          {record.isOpen ? labels.record.hide : labels.record.show}
        </button>
        {onOpenRelated !== undefined && (
          <button
            type="button"
            className={styles.linkButton}
            onClick={() => onOpenRelated(relatedWindow)}
          >
            {labels.related[relatedWindow]}
          </button>
        )}
      </div>
      {record.isOpen && (
        <div id={recordId}>
          <JobRecord detail={record.detail} now={now} />
        </div>
      )}
    </li>
  );
}
