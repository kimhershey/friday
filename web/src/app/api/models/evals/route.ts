/**
 * @file route.ts
 * @description GET /api/models/evals — 지금 모델, 학습 결과물, 그 평가와 교체 판정을 알립니다(TR-04).
 * @module app/api/models/evals/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchEvalBoard } from "@/features/models/services/evalsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * "학습 결과물" 탭의 전체 값을 답합니다.
 * @returns {Promise<Response>} 지금 모델, 학습 결과물, 되돌리기 가능 여부
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchEvalBoard(), getServerStrings());
});
