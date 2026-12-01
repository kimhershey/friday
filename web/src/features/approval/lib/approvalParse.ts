/**
 * @file approvalParse.ts
 * @description 상태 스트림이 준 승인 요청 목록과, 웹 서버가 준 지난 결정의 모양을 확인해 읽습니다.
 * @module features/approval/lib/approvalParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  APPROVAL_GRADES,
  DECISION_CHANNELS,
  REQUEST_CHANNELS,
  RESOLVED_STATUSES,
  type Approval,
  type ApprovalGrade,
  type PendingApprovals,
  type RequestChannel,
  type ResolvedApproval,
} from "@/features/approval/types/approval";

/**
 * 값이 글이면 그대로, 아니면 null로 읽습니다.
 * @param {unknown} value - 확인할 값
 * @returns {string | null} 비어 있지 않은 글 또는 null
 */
function optionalText(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/**
 * 승인 요청 하나를 읽습니다.
 * @param {unknown} data - 승인 요청의 JSON
 * @returns {Approval | null} 읽은 요청. 모양이 다르면 null
 */
export function parseApproval(data: unknown): Approval | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title, grade, created_at: createdAt, expires_at: expiresAt } = data;
  const channel: unknown = data.request_channel;
  if (typeof id !== "string" || typeof title !== "string" || typeof createdAt !== "string") {
    return null;
  }
  if (!APPROVAL_GRADES.some((item) => item === grade)) {
    return null;
  }
  if (!REQUEST_CHANNELS.some((item) => item === channel)) {
    return null;
  }
  const expiresAtMs = typeof expiresAt === "string" ? Date.parse(expiresAt) : Number.NaN;
  if (Number.isNaN(expiresAtMs)) {
    return null;
  }
  return {
    id,
    title,
    target: optionalText(data.target),
    impact: optionalText(data.impact),
    detail: optionalText(data.detail),
    grade: grade as ApprovalGrade,
    gradeReason: optionalText(data.grade_reason),
    requestChannel: channel as RequestChannel,
    createdAt,
    expiresAtMs,
  };
}

/**
 * 대답을 기다리는 승인 요청의 목록을 읽습니다.
 * @param {unknown} data - 상태 스트림의 approvals 사건 내용
 * @param {number} receivedAtMs - 받은 때의 이 화면의 시각(ms)
 * @returns {PendingApprovals | null} 읽은 목록. 모양이 다르면 null
 */
export function parsePendingApprovals(
  data: unknown,
  receivedAtMs: number,
): PendingApprovals | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const serverTime: unknown = data.server_time;
  const serverMs = typeof serverTime === "string" ? Date.parse(serverTime) : Number.NaN;
  if (Number.isNaN(serverMs)) {
    return null;
  }

  const items: Approval[] = [];
  for (const entry of data.items) {
    const approval = parseApproval(entry);
    if (approval === null) {
      return null;
    }
    items.push(approval);
  }
  return { items, clockOffsetMs: serverMs - receivedAtMs };
}

/**
 * 끝난 승인 요청 하나를 읽습니다.
 * @param {unknown} data - 승인 요청의 JSON
 * @returns {ResolvedApproval | null} 읽은 요청. 모양이 다르면 null
 */
function parseResolvedApproval(data: unknown): ResolvedApproval | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title, grade, resolved_at: resolvedAt } = data;
  const hasBasics =
    typeof id === "string" &&
    typeof title === "string" &&
    typeof grade === "number" &&
    typeof resolvedAt === "string";
  if (!hasBasics) {
    return null;
  }
  const status = RESOLVED_STATUSES.find((item) => item === data.status);
  if (status === undefined) {
    return null;
  }
  // 결정한 길: 시간 초과와 취소에는 없습니다. 모르는 값은 받지 않습니다.
  if (data.decided_via === null) {
    return { id, title, grade, status, decidedVia: null, resolvedAt };
  }
  const decidedVia = DECISION_CHANNELS.find((item) => item === data.decided_via);
  if (decidedVia === undefined) {
    return null;
  }
  return { id, title, grade, status, decidedVia, resolvedAt };
}

/**
 * 지난 결정의 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {ResolvedApproval[] | null} 읽은 목록(새것부터). 모양이 다르면 null
 */
export function parseResolvedApprovals(data: unknown): ResolvedApproval[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const items: ResolvedApproval[] = [];
  for (const entry of data.items) {
    const approval = parseResolvedApproval(entry);
    if (approval === null) {
      return null;
    }
    items.push(approval);
  }
  return items;
}
