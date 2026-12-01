/**
 * @file route.ts
 * @description DELETE /api/models/{번호} — 모델을 등록부와 Data Storage에서 지웁니다.
 * @module app/api/models/[modelId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteModel } from "@/features/models/services/modelsServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/models/[modelId]">;

/**
 * 모델을 지웁니다. 자리에 꽂혀 있거나 가져오는 중이면 백엔드가 거절합니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { modelId } = await context.params;
  return backendResultToResponse(await deleteModel(requireUuid(modelId)), getServerStrings());
});
