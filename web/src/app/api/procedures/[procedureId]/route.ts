/**
 * @file route.ts
 * @description DELETE /api/procedures/{번호} — 저장한 절차를 지웁니다.
 * @module app/api/procedures/[procedureId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteProcedure } from "@/features/procedures/services/procedureServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/procedures/[procedureId]">;

/**
 * 작업 창의 "지우기" 단추를 백엔드에 전합니다.
 * @returns {Promise<Response>} 내용 없는 성공 또는 오류
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { procedureId } = await context.params;
  return backendResultToResponse(
    await deleteProcedure(requireUuid(procedureId)),
    getServerStrings(),
  );
});
