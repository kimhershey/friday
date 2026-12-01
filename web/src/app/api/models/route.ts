/**
 * @file route.ts
 * @description GET /api/models — 등록부의 모델을 알립니다. 모델 창이 부릅니다.
 * @module app/api/models/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchModels } from "@/features/models/services/modelsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 등록부의 모델을 답합니다.
 * @returns {Promise<Response>} 모델 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchModels(), getServerStrings());
});
