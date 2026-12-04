/**
 * @file route.ts
 * @description PATCH /api/training-samples/{번호} — 검토 화면의 결정(확정, 제외, 평가 문항으로, 다시 후보로)을 표본에 남깁니다.
 * @module app/api/training-samples/[sampleId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { decideTrainingSample } from "@/features/feedback/services/sampleServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/training-samples/[sampleId]">;

/**
 * 표본 하나의 상태를 옮깁니다. 고친 답을 함께 적으면 그 글이 표본의 답이 됩니다.
 * @returns {Promise<Response>} 바뀐 표본
 */
export const PATCH = withLocalApi<Context>(async (request, context) => {
  const { sampleId } = await context.params;
  const body = await readJsonObject(request);
  const result = await decideTrainingSample(requireUuid(sampleId), body);
  return backendResultToResponse(result, getServerStrings());
});
