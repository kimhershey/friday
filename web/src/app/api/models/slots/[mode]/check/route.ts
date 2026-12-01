/**
 * @file route.ts
 * @description POST /api/models/slots/{모드}/check — 고른 조합의 GPU 메모리를 저장하지 않고 셈합니다.
 * @module app/api/models/slots/[mode]/check/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireOneOf, withLocalApi } from "@/common/server/localApi";
import { checkSlotBoard } from "@/features/models/services/modelsServer";
import { OPERATING_MODES } from "@/features/models/types/models";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/models/slots/[mode]/check">;

/**
 * 고른 조합의 자리 배정 묶음을 답합니다.
 * @returns {Promise<Response>} 그 조합의 GPU 메모리 셈
 */
export const POST = withLocalApi<Context>(async (request, context) => {
  const { mode } = await context.params;
  const body = await readJsonObject(request);
  const result = await checkSlotBoard(requireOneOf(mode, OPERATING_MODES), body);
  return backendResultToResponse(result, getServerStrings());
});
