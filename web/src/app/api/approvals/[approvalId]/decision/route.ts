/**
 * @file route.ts
 * @description POST /api/approvals/{번호}/decision — 기다리는 승인 요청에 화면에서 승인이나 거부로 답합니다.
 * @module app/api/approvals/[approvalId]/decision/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { sendApprovalDecision } from "@/features/approval/services/approvalServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/approvals/[approvalId]/decision">;

/**
 * 화면에서 내린 결정을 백엔드에 전합니다.
 * @returns {Promise<Response>} 끝난 요청
 */
export const POST = withLocalApi<Context>(async (request, context) => {
  const { approvalId } = await context.params;
  const body = await readJsonObject(request);
  const result = await sendApprovalDecision(requireUuid(approvalId), body);
  return backendResultToResponse(result, getServerStrings());
});
