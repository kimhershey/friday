/**
 * @file route.ts
 * @description GET /api/models/slots/{모드} — 자리 배정을 알립니다. PUT — 자리 배정을 저장합니다.
 * @module app/api/models/slots/[mode]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireOneOf, withLocalApi } from "@/common/server/localApi";
import { fetchSlotBoard, saveSlotBoard } from "@/features/models/services/modelsServer";
import { OPERATING_MODES } from "@/features/models/types/models";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/models/slots/[mode]">;

/**
 * 운영 모드의 자리 배정과 GPU 메모리 셈을 답합니다.
 * @returns {Promise<Response>} 자리 배정 묶음
 */
export const GET = withLocalApi<Context>(async (_request, context) => {
  const { mode } = await context.params;
  const result = await fetchSlotBoard(requireOneOf(mode, OPERATING_MODES));
  return backendResultToResponse(result, getServerStrings());
});

/**
 * 자리 배정을 저장합니다. 예산을 넘는 조합은 백엔드가 거절하고 얼마나 넘는지 알립니다.
 * @returns {Promise<Response>} 저장된 자리 배정 묶음
 */
export const PUT = withLocalApi<Context>(async (request, context) => {
  const { mode } = await context.params;
  const body = await readJsonObject(request);
  const result = await saveSlotBoard(requireOneOf(mode, OPERATING_MODES), body);
  return backendResultToResponse(result, getServerStrings());
});
