/**
 * @file route.ts
 * @description POST /api/models/{번호}/evals/{동작} — 학습 결과물의 평가를 시작하거나 멈추고, 교체합니다(TR-04).
 * @module app/api/models/[modelId]/evals/[action]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireOneOf, requireUuid, withLocalApi } from "@/common/server/localApi";
import { runEvalAction } from "@/features/models/services/evalsServer";
import { EVAL_ACTIONS } from "@/features/models/types/evals";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/models/[modelId]/evals/[action]">;

/**
 * 학습 결과물에 동작 하나를 합니다. 정해진 동작만 받습니다.
 * @returns {Promise<Response>} 바뀐 뒤의 전체 값
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { modelId, action } = await context.params;
  const result = await runEvalAction(requireUuid(modelId), requireOneOf(action, EVAL_ACTIONS));
  return backendResultToResponse(result, getServerStrings());
});
