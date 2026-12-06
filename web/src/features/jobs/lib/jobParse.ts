/**
 * @file jobParse.ts
 * @description 백엔드가 준 작업의 목록과 한 건의 진행 기록을 읽습니다. 모양이 다른 값은 받지 않습니다.
 * @module features/jobs/lib/jobParse
 */

import {
  JOB_EVENT_KINDS,
  JOB_KINDS,
  JOB_STATUSES,
  type Job,
  type JobBoard,
  type JobDetail,
  type JobEvent,
} from "@/features/jobs/types/job";

/**
 * 값이 정해 둔 낱말 가운데 하나인지 확인합니다.
 * @param {readonly T[]} words - 정해 둔 낱말
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 낱말이면 true
 */
function isOneOf<T extends string>(words: readonly T[], value: unknown): value is T {
  return words.some((word) => word === value);
}

/** 글이거나 null인 값을 읽습니다. 다른 모양이면 undefined를 줍니다. */
function readNullableText(value: unknown): string | null | undefined {
  if (value === null || typeof value === "string") {
    return value;
  }
  return undefined;
}

/**
 * 작업 하나를 읽습니다.
 * @param {unknown} data - 작업의 JSON
 * @returns {Job | null} 읽은 작업. 모양이 다르면 null
 */
export function parseJob(data: unknown): Job | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { id, kind, status, progress } = record;
  const step = readNullableText(record.step);
  const errorCode = readNullableText(record.error_code);
  const startedAt = readNullableText(record.started_at);
  const finishedAt = readNullableText(record.finished_at);

  // 낱말과 글의 모양을 확인합니다.
  if (typeof id !== "string" || !isOneOf(JOB_KINDS, kind) || !isOneOf(JOB_STATUSES, status)) {
    return null;
  }
  const hasTexts =
    step !== undefined &&
    errorCode !== undefined &&
    startedAt !== undefined &&
    finishedAt !== undefined &&
    typeof record.created_at === "string";
  if (!hasTexts) {
    return null;
  }
  // 수와 표시의 모양을 확인합니다.
  const hasNumbers =
    typeof record.step_number === "number" &&
    typeof record.step_count === "number" &&
    (progress === null || typeof progress === "number") &&
    typeof record.is_cancel_requested === "boolean";
  if (!hasNumbers) {
    return null;
  }
  return {
    id,
    kind,
    status,
    step,
    stepNumber: record.step_number as number,
    stepCount: record.step_count as number,
    progress: progress as number | null,
    isCancelRequested: record.is_cancel_requested as boolean,
    errorCode,
    createdAt: record.created_at as string,
    startedAt,
    finishedAt,
  };
}

/**
 * 작업의 목록을 읽습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {JobBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseJobBoard(data: unknown): JobBoard | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  if (!Array.isArray(record.items) || typeof record.unfinished_count !== "number") {
    return null;
  }
  const items: Job[] = [];
  for (const raw of record.items) {
    const job = parseJob(raw);
    if (job === null) {
      return null;
    }
    items.push(job);
  }
  return { items, unfinishedCount: record.unfinished_count };
}

/** 진행 기록 한 줄을 읽습니다. 모양이 다르면 null을 줍니다. */
function parseJobEvent(data: unknown): JobEvent | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const { id, kind, message, created_at: createdAt } = data as Record<string, unknown>;
  const isValid =
    typeof id === "number" &&
    isOneOf(JOB_EVENT_KINDS, kind) &&
    typeof message === "string" &&
    typeof createdAt === "string";
  if (!isValid) {
    return null;
  }
  return { id, kind, message, createdAt };
}

/**
 * 작업 한 건과 그 진행 기록을 읽습니다.
 * @param {unknown} data - 한 건의 JSON
 * @returns {JobDetail | null} 읽은 값. 모양이 다르면 null
 */
export function parseJobDetail(data: unknown): JobDetail | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const job = parseJob(record.job);
  if (job === null || !Array.isArray(record.events)) {
    return null;
  }
  const events: JobEvent[] = [];
  for (const raw of record.events) {
    const event = parseJobEvent(raw);
    if (event === null) {
      return null;
    }
    events.push(event);
  }
  return { job, events };
}
