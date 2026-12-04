/**
 * @file route.ts
 * @description POST /api/models/evals/rollback — 대화 모델을 가장 나중에 바꾸기 전의 것으로 되돌립니다(TR-04).
 * @module app/api/models/evals/rollback/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { rollbackChatModel } from "@/features/models/services/evalsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 대화 모델을 이전 것으로 되돌립니다.
 * @returns {Promise<Response>} 바뀐 뒤의 전체 값
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await rollbackChatModel(), getServerStrings());
});
