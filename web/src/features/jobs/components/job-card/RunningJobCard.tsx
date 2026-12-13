/**
 * @file RunningJobCard.tsx
 * @description 작업 창의 진행 중 탭에 놓이는 카드 — 기다리거나 수행 중인 작업 하나의 단계, 걸린 시간, 진행 막대, 취소 단추를 그립니다(시안 WJobs).
 * @module features/jobs/components/job-card/RunningJobCard
 *
 * 취소는 되돌릴 수 없으므로 한 번 더 눌러 확인합니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  canCancel,
  elapsedSeconds,
  formatDuration,
  formatMoment,
  progressPercent,
  relatedWindowOf,
} from "@/features/jobs/lib/jobView";
import type { Job, JobRelatedWindow } from "@/features/jobs/types/job";
import { useLocale } from "@/i18n/useLocale";

import styles from "./RunningJobCard.module.css";

type RunningJobCardProps = {
  /** 기다리거나 수행 중인 작업 */
  job: Job;
  /** 지금 시각. 걸린 시간을 셉니다. */
  now: Date;
  /** 취소 단추를 눌렀을 때 */
  onCancel: (jobId: string) => void;
  /** 그 작업을 만든 기능 창을 엽니다. 없으면 여는 단추를 두지 않습니다. */
  onOpenRelated?: (window: JobRelatedWindow) => void;
};

/**
 * 진행 중인 작업 하나의 카드를 그립니다.
 * @param {RunningJobCardProps} props - 작업, 지금 시각, 동작
 * @returns {ReactNode} 제목, 상태 줄, 진행 막대, 단추
 */
export function RunningJobCard({
  job,
  now,
  onCancel,
  onOpenRelated,
}: RunningJobCardProps): ReactNode {
  const { strings, t, locale } = useLocale();
  // 취소를 한 번 눌러 확인을 기다리는 중인지.
  const [isConfirmingCancel, setIsConfirmingCancel] = useState(false);
  const labels = strings.jobs;
  const title = labels.kinds[job.kind];
  const relatedWindow = relatedWindowOf(job.kind);
  const percent = progressPercent(job);
  const elapsed = elapsedSeconds(job, now);

  // 상태 줄: 기다리는 중이면 등록한 때, 수행 중이면 단계의 순번과 걸린 시간.
  const statusLabel = job.isCancelRequested ? labels.cancelling : labels.statuses[job.status];
  const elapsedText = formatDuration(elapsed ?? 0);
  let statusLine = t("jobs.queuedLine", {
    status: statusLabel,
    time: formatMoment(job.createdAt, now, locale),
  });
  if (job.status === "running" && job.stepNumber > 0) {
    statusLine = t("jobs.runningLine", {
      status: statusLabel,
      number: job.stepNumber,
      count: job.stepCount,
      elapsed: elapsedText,
    });
  } else if (job.status === "running") {
    statusLine = t("jobs.runningLineNoStep", { status: statusLabel, elapsed: elapsedText });
  }

  // 단계 줄: 지금 하는 단계의 이름. 아직 시작하지 않았으면 그 작업이 하는 일.
  let stepLine: string = labels.kindHints[job.kind];
  if (job.step !== null) {
    const stepName = pickLabel(labels.steps[job.kind], job.step, job.step);
    stepLine = t("jobs.stepLine", { step: stepName });
  }

  /** 확인까지 눌렀을 때 취소를 요청하고 확인 상태를 풉니다. */
  const confirmCancel = (): void => {
    setIsConfirmingCancel(false);
    onCancel(job.id);
  };
  // 그사이 작업이 끝나 가 취소할 수 없게 되면 확인 단추도 거둡니다.
  const asksConfirm = isConfirmingCancel && canCancel(job);

  return (
    <li className={styles.card}>
      <div className={styles.head}>
        <strong className={styles.title}>{title}</strong>
        <span className={styles.status}>{statusLine}</span>
      </div>
      <progress
        className={styles.progress}
        max={100}
        value={percent}
        aria-label={t("jobs.progressLabel", { title })}
      />
      <p className={styles.step}>{stepLine}</p>
      <div className={styles.actions}>
        {onOpenRelated !== undefined && (
          <button
            type="button"
            className={styles.button}
            onClick={() => onOpenRelated(relatedWindow)}
          >
            {labels.related[relatedWindow]}
          </button>
        )}
        {!asksConfirm && (
          <button
            type="button"
            className={styles.dangerButton}
            disabled={!canCancel(job)}
            onClick={() => setIsConfirmingCancel(true)}
          >
            {labels.cancel}
          </button>
        )}
        {asksConfirm && (
          <>
            <button type="button" className={styles.dangerButton} onClick={confirmCancel}>
              {labels.confirmCancel}
            </button>
            <button
              type="button"
              className={styles.button}
              onClick={() => setIsConfirmingCancel(false)}
            >
              {labels.keepRunning}
            </button>
          </>
        )}
      </div>
    </li>
  );
}
