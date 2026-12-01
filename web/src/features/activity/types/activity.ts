/**
 * @file activity.ts
 * @description 활동 기록 창이 다루는 값의 모양 — 기록 한 건, 목록, 거르는 조건입니다.
 * @module features/activity/types/activity
 */

import type { RequestChannel } from "@/features/approval/types/approval";

/** 도구 호출 하나가 어떻게 끝났는지(백엔드의 낱말). */
export const ACTIVITY_OUTCOMES = [
  "succeeded",
  "failed",
  "denied",
  "refused",
  "approval_timed_out",
  "cancelled",
  "invalid",
  "timed_out",
] as const;

export type ActivityOutcome = (typeof ACTIVITY_OUTCOMES)[number];

/** 승인 요청이 어떻게 끝났는지(백엔드의 낱말). */
export const APPROVAL_STATUSES = ["pending", "approved", "denied", "timed_out", "cancelled"] as const;

export type ApprovalStatus = (typeof APPROVAL_STATUSES)[number];

/** 승인이나 거부를 받은 길. */
export const DECISION_CHANNELS = ["voice", "screen"] as const;

export type DecisionChannel = (typeof DECISION_CHANNELS)[number];

/** 권한 등급의 범위. */
export const MIN_GRADE = 0;
export const MAX_GRADE = 4;

export type Activity = {
  id: string;
  /** 한 일을 한 줄로 적은 이름 */
  title: string;
  /** 동작의 대상. 없으면 null */
  target: string | null;
  /** 명령 원문처럼 그대로 보일 글. 없으면 null */
  detail: string | null;
  /** 판정한 등급 */
  grade: number;
  /** 도구의 기본 등급 */
  baseGrade: number;
  /** 기본 등급에서 올린 까닭 */
  gradeReasons: string[];
  /** 요청한 길 */
  requestChannel: RequestChannel;
  /** 사용자가 한 말. 없으면 null */
  requestText: string | null;
  /** 승인 요청이 어떻게 끝났는지. 승인이 필요 없었으면 null */
  approvalStatus: ApprovalStatus | null;
  /** 승인이나 거부를 받은 길. 없으면 null */
  approvalChannel: DecisionChannel | null;
  /** 어떻게 끝났는지 */
  outcome: ActivityOutcome;
  /** 결과를 한 줄로 적은 글. 없으면 null */
  resultSummary: string | null;
  /** 실행에 걸린 시간(ms). 실행하지 않았으면 null */
  durationMs: number | null;
  /** 기록한 때(ISO 8601) */
  createdAt: string;
};

export type ActivityPage = {
  /** 조건에 맞는 기록(새것부터) */
  items: Activity[];
  /** 조건에 맞는 기록의 전체 건수 */
  total: number;
};

/** 기간을 거르는 선택. */
export const ACTIVITY_PERIODS = ["today", "week", "custom"] as const;

export type ActivityPeriod = (typeof ACTIVITY_PERIODS)[number];

/** 결과를 거르는 선택. */
export const RESULT_FILTERS = ["all", "succeeded", "failed", "denied", "cancelled"] as const;

export type ResultFilter = (typeof RESULT_FILTERS)[number];

/** 승인을 거르는 선택. */
export const APPROVAL_FILTERS = ["all", "approved", "denied", "timed_out"] as const;

export type ApprovalFilter = (typeof APPROVAL_FILTERS)[number];

/** 등급을 거르는 선택. */
export const GRADE_FILTERS = ["all", "direct", "grade2", "grade3", "grade4"] as const;

export type GradeFilter = (typeof GRADE_FILTERS)[number];

export type ActivityFilters = {
  /** 찾는 말 */
  text: string;
  period: ActivityPeriod;
  /** 기간 지정의 첫날(YYYY-MM-DD). 비어 있으면 처음부터 */
  fromDate: string;
  /** 기간 지정의 마지막 날(YYYY-MM-DD). 비어 있으면 지금까지 */
  toDate: string;
  result: ResultFilter;
  approval: ApprovalFilter;
  grade: GradeFilter;
};

/** 창을 처음 열었을 때의 조건: 오늘의 모든 기록. */
export const DEFAULT_ACTIVITY_FILTERS: ActivityFilters = {
  text: "",
  period: "today",
  fromDate: "",
  toDate: "",
  result: "all",
  approval: "all",
  grade: "all",
};
