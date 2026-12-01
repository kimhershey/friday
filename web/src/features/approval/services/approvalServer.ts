/**
 * @file approvalServer.ts
 * @description 웹 서버 쪽에서 백엔드의 승인 API(IF-02)를 부릅니다.
 * @module features/approval/services/approvalServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const APPROVALS_PATH = "/approvals";

/**
 * 기다리는 승인 요청에 화면에서 내린 결정을 보냅니다. 권한과 요청의 상태는 백엔드가 다시 확인합니다.
 * @param {string} approvalId - 확인된 요청 번호
 * @param {Record<string, unknown>} body - 결정(approve 또는 deny)
 * @returns {Promise<BackendResult>} 끝난 요청
 */
export function sendApprovalDecision(
  approvalId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("POST", `${APPROVALS_PATH}/${approvalId}/decision`, { body });
}

/**
 * 끝난 승인 요청을 새것부터 묻습니다.
 * @param {number} limit - 가져올 건수
 * @returns {Promise<BackendResult>} 끝난 요청의 목록
 */
export function fetchResolvedApprovals(limit: number): Promise<BackendResult> {
  return requestBackendJson("GET", `${APPROVALS_PATH}/resolved?limit=${limit}`);
}
