/**
 * @file activityParse.ts
 * @description 웹 서버가 준 활동 기록 목록의 모양을 확인해 읽습니다.
 * @module features/activity/lib/activityParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  ACTIVITY_OUTCOMES,
  APPROVAL_STATUSES,
  DECISION_CHANNELS,
  type Activity,
  type ActivityOutcome,
  type ActivityPage,
  type ApprovalStatus,
  type DecisionChannel,
} from "@/features/activity/types/activity";
import { REQUEST_CHANNELS, type RequestChannel } from "@/features/approval/types/approval";

/**
 * 값이 정해진 낱말 가운데 하나면 그 낱말을, 아니면 null을 돌려줍니다.
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @param {unknown} value - 확인할 값
 * @returns {T | null} 아는 낱말 또는 null
 */
function oneOf<T extends string>(allowed: readonly T[], value: unknown): T | null {
  return allowed.find((item) => item === value) ?? null;
}

/**
 * 값이 글이면 그대로, 아니면 null로 읽습니다.
 * @param {unknown} value - 확인할 값
 * @returns {string | null} 비어 있지 않은 글 또는 null
 */
function optionalText(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/**
 * 활동 기록 한 건을 읽습니다.
 * @param {unknown} data - 기록의 JSON
 * @returns {Activity | null} 읽은 기록. 모양이 다르면 null
 */
export function parseActivity(data: unknown): Activity | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title, grade, base_grade: baseGrade, created_at: createdAt } = data;
  const hasBasics =
    typeof id === "string" &&
    typeof title === "string" &&
    typeof grade === "number" &&
    typeof baseGrade === "number" &&
    typeof createdAt === "string";
  if (!hasBasics) {
    return null;
  }

  // 낱말로 오는 항목은 아는 낱말일 때만 받습니다.
  const outcome = oneOf<ActivityOutcome>(ACTIVITY_OUTCOMES, data.outcome);
  const requestChannel = oneOf<RequestChannel>(REQUEST_CHANNELS, data.request_channel);
  if (outcome === null || requestChannel === null) {
    return null;
  }
  const reasons: unknown = data.grade_reasons;
  const gradeReasons = Array.isArray(reasons)
    ? reasons.filter((reason): reason is string => typeof reason === "string")
    : [];

  return {
    id,
    title,
    target: optionalText(data.target),
    detail: optionalText(data.detail),
    grade,
    baseGrade,
    gradeReasons,
    requestChannel,
    requestText: optionalText(data.request_text),
    approvalStatus: oneOf<ApprovalStatus>(APPROVAL_STATUSES, data.approval_status),
    approvalChannel: oneOf<DecisionChannel>(DECISION_CHANNELS, data.approval_channel),
    outcome,
    resultSummary: optionalText(data.result_summary),
    durationMs: typeof data.duration_ms === "number" ? data.duration_ms : null,
    createdAt,
  };
}

/**
 * 활동 기록의 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {ActivityPage | null} 읽은 목록. 모양이 다르면 null
 */
export function parseActivityPage(data: unknown): ActivityPage | null {
  if (!isRecord(data) || !Array.isArray(data.items) || typeof data.total !== "number") {
    return null;
  }
  const items: Activity[] = [];
  for (const entry of data.items) {
    const activity = parseActivity(entry);
    if (activity === null) {
      return null;
    }
    items.push(activity);
  }
  return { items, total: data.total };
}
