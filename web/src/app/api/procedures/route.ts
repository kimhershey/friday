/**
 * @file route.ts
 * @description GET /api/procedures — 저장한 절차를 알립니다. 작업 창의 "저장된 절차" 탭이 부릅니다.
 * @module app/api/procedures/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchProcedures } from "@/features/procedures/services/procedureServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 저장한 절차의 목록을 답합니다.
 * @returns {Promise<Response>} 절차와 저장할 수 있는 수
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchProcedures(), getServerStrings());
});
