/**
 * @file approval.ts
 * @description 승인(WEB-APRV)의 타입 — 대답을 기다리는 승인 요청과 화면에서 내리는 결정입니다.
 * @module features/approval/types/approval
 *
 * 낱말은 백엔드(shared/domain/tools.py, backend/app/schemas/approvals.py)와 같습니다.
 */

/** 동작을 요청한 길. */
export const REQUEST_CHANNELS = ["voice", "screen", "task", "unattended"] as const;

export type RequestChannel = (typeof REQUEST_CHANNELS)[number];

/** 승인을 받는 등급. 2등급은 되돌릴 수 있는 변경, 3등급은 되돌릴 수 없는 변경입니다. */
export const APPROVAL_GRADES = [2, 3] as const;

export type ApprovalGrade = (typeof APPROVAL_GRADES)[number];

/** 화면에서 내리는 결정. */
export type ApprovalDecision = "approve" | "deny";

export type Approval = {
  id: string;
  /** 무엇을 하려는지 한 줄 */
  title: string;
  /** 대상 */
  target: string | null;
  /** 수행하면 생기는 영향 */
  impact: string | null;
  /** 그대로 보여 줄 내용(셸 명령 등) */
  detail: string | null;
  grade: ApprovalGrade;
  /** 기본 등급에서 올렸으면 그 까닭 */
  gradeReason: string | null;
  requestChannel: RequestChannel;
  /** 요청한 때(ISO 8601) */
  createdAt: string;
  /** 이때까지 대답이 없으면 취소됩니다(ms, 서버 시각). */
  expiresAtMs: number;
};

export type PendingApprovals = {
  /** 대답을 기다리는 요청(먼저 요청한 것부터) */
  items: readonly Approval[];
  /** 서버 시각에서 이 화면의 시각을 뺀 값(ms). 남은 시간을 셀 때 더합니다. */
  clockOffsetMs: number;
};

/** 기다리는 요청이 없을 때의 값. */
export const NO_PENDING_APPROVALS: PendingApprovals = { items: [], clockOffsetMs: 0 };
