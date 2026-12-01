/**
 * @file route.ts
 * @description GET /api/approvals/resolved — 지난 결정(끝난 승인 요청)을 새것부터 알립니다. 승인과 권한 창이 부릅니다.
 * @module app/api/approvals/resolved/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchResolvedApprovals } from "@/features/approval/services/approvalServer";
import { getServerStrings } from "@/i18n/server";

/** 창에 보이는 지난 결정의 건수. 더 오래된 것은 활동 기록 창에서 봅니다. */
const RESOLVED_LIMIT = 20;

/**
 * 지난 결정을 새것부터 답합니다.
 * @returns {Promise<Response>} 끝난 승인 요청의 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchResolvedApprovals(RESOLVED_LIMIT), getServerStrings());
});
