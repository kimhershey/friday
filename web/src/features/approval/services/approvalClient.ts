/**
 * @file approvalClient.ts
 * @description 브라우저가 웹 서버(BFF)의 승인 API를 부릅니다.
 * @module features/approval/services/approvalClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseResolvedApprovals } from "@/features/approval/lib/approvalParse";
import type { ApprovalDecision, ResolvedApproval } from "@/features/approval/types/approval";

const APPROVALS_API_PATH = "/api/approvals";

/** 상태 스트림에서 기다리는 승인 요청의 목록을 알리는 사건의 이름. 백엔드와 같습니다. */
export const APPROVALS_EVENT = "approvals";

/**
 * 기다리는 승인 요청에 승인이나 거부로 답합니다. 바뀐 목록은 상태 스트림으로 옵니다.
 * @param {string} approvalId - 요청 번호
 * @param {ApprovalDecision} decision - 승인 또는 거부
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestApprovalDecision(
  approvalId: string,
  decision: ApprovalDecision,
): Promise<ApiResult<null>> {
  const path = `${APPROVALS_API_PATH}/${encodeURIComponent(approvalId)}/decision`;
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ decision }) };
  return discardValue(await requestJson(path, init));
}

/**
 * 지난 결정을 새것부터 가져옵니다.
 * @returns {Promise<ApiResult<ResolvedApproval[]>>} 끝난 승인 요청의 목록
 */
export async function requestResolvedApprovals(): Promise<ApiResult<ResolvedApproval[]>> {
  const result = await requestJson(`${APPROVALS_API_PATH}/resolved`);
  return parseResult(result, parseResolvedApprovals);
}
