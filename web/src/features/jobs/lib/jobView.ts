/**
 * @file jobView.ts
 * @description 작업 창에 보일 값을 계산합니다 — 끝났는지, 걸린 시간, 진행 막대의 너비, 시각의 글입니다.
 * @module features/jobs/lib/jobView
 */

import type { Job, JobKind, JobRelatedWindow, JobStatus } from "@/features/jobs/types/job";

const FINISHED_STATUSES: readonly JobStatus[] = ["succeeded", "failed", "cancelled"];
const RELATED_WINDOW_BY_KIND: Readonly<Record<JobKind, JobRelatedWindow>> = {
  model_import: "models",
  model_eval: "models",
  dataset_export: "trainingData",
  auto_score: "trainingData",
  backup: "settings",
};
const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;

/**
 * 작업이 끝났는지 봅니다.
 * @param {Job} job - 작업
 * @returns {boolean} 성공, 실패, 취소 가운데 하나로 끝났으면 true
 */
export function isFinished(job: Job): boolean {
  return FINISHED_STATUSES.includes(job.status);
}

/**
 * 작업을 취소할 수 있는지 봅니다. 이미 취소를 요청한 작업은 다시 누르지 못합니다.
 * @param {Job} job - 작업
 * @returns {boolean} 끝나지 않았고 취소를 요청한 적이 없으면 true
 */
export function canCancel(job: Job): boolean {
  return !isFinished(job) && !job.isCancelRequested;
}

/**
 * 작업이 걸린 시간을 초로 셉니다. 실행 중이면 지금까지, 끝났으면 끝난 때까지입니다.
 * @param {Job} job - 작업
 * @param {Date} now - 지금 시각
 * @returns {number | null} 걸린 초. 아직 시작하지 않았으면 null
 */
export function elapsedSeconds(job: Job, now: Date): number | null {
  if (job.startedAt === null) {
    return null;
  }
  const startedMs = Date.parse(job.startedAt);
  const endedMs = job.finishedAt === null ? now.getTime() : Date.parse(job.finishedAt);
  if (Number.isNaN(startedMs) || Number.isNaN(endedMs)) {
    return null;
  }
  return Math.max(0, Math.floor((endedMs - startedMs) / MS_PER_SECOND));
}

/**
 * 초를 "분:초"나 "시:분:초"로 적습니다(시안의 04:12).
 * @param {number} totalSeconds - 걸린 초
 * @returns {string} 두 자리씩 맞춘 글
 */
export function formatDuration(totalSeconds: number): string {
  const seconds = totalSeconds % SECONDS_PER_MINUTE;
  const totalMinutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const minutes = totalMinutes % MINUTES_PER_HOUR;
  const hours = Math.floor(totalMinutes / MINUTES_PER_HOUR);
  const pad = (value: number): string => String(value).padStart(2, "0");
  if (hours > 0) {
    return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
  }
  return `${pad(minutes)}:${pad(seconds)}`;
}

/**
 * 진행 막대의 너비를 퍼센트로 정합니다. 진행 정도를 모르면 단계의 순번으로 어림합니다.
 * @param {Job} job - 작업
 * @returns {number} 0부터 100 사이의 수
 */
export function progressPercent(job: Job): number {
  let ratio = 0;
  if (job.progress !== null) {
    ratio = job.progress;
  } else if (job.stepCount > 0) {
    ratio = job.stepNumber / job.stepCount;
  }
  return Math.round(Math.min(1, Math.max(0, ratio)) * 100);
}

/**
 * 시각을 화면의 시와 분으로 적습니다. 오늘이 아니면 날짜를 앞에 붙입니다.
 * @param {string} iso - 시각(ISO 8601)
 * @param {Date} now - 지금 시각
 * @param {string} locale - 화면의 언어
 * @returns {string} 시각의 글. 읽지 못하면 빈 글
 */
export function formatMoment(iso: string, now: Date, locale: string): string {
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) {
    return "";
  }
  const isToday = moment.toDateString() === now.toDateString();
  const options: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit", hour12: false };
  if (!isToday) {
    options.month = "numeric";
    options.day = "numeric";
  }
  return new Intl.DateTimeFormat(locale, options).format(moment);
}

/**
 * 작업의 자세한 내용을 볼 수 있는 기능 창을 고릅니다.
 * @param {JobKind} kind - 작업의 종류
 * @returns {JobRelatedWindow} 그 작업을 만든 기능 창
 */
export function relatedWindowOf(kind: JobKind): JobRelatedWindow {
  return RELATED_WINDOW_BY_KIND[kind];
}

/**
 * 목록을 진행 중인 작업과 끝난 작업으로 나눕니다. 받은 순서는 그대로 둡니다.
 * @param {readonly Job[]} jobs - 작업의 목록
 * @returns {{ running: Job[]; finished: Job[] }} 나눈 두 묶음
 */
export function splitJobs(jobs: readonly Job[]): { running: Job[]; finished: Job[] } {
  const running: Job[] = [];
  const finished: Job[] = [];
  for (const job of jobs) {
    if (isFinished(job)) {
      finished.push(job);
    } else {
      running.push(job);
    }
  }
  return { running, finished };
}
