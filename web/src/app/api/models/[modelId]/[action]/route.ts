/**
 * @file route.ts
 * @description POST /api/models/{번호}/{동작} — 가져오기 취소, 보관, 되살리기를 합니다.
 * @module app/api/models/[modelId]/[action]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireOneOf, requireUuid, withLocalApi } from "@/common/server/localApi";
import { runModelAction } from "@/features/models/services/modelsServer";
import { MODEL_ACTIONS } from "@/features/models/types/models";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/models/[modelId]/[action]">;

/**
 * 모델에 동작 하나를 합니다. 정해진 동작만 받습니다.
 * @returns {Promise<Response>} 바뀐 모델
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { modelId, action } = await context.params;
  const result = await runModelAction(requireUuid(modelId), requireOneOf(action, MODEL_ACTIONS));
  return backendResultToResponse(result, getServerStrings());
});
