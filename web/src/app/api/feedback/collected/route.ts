/**
 * @file route.ts
 * @description DELETE /api/feedback/collected — 모은 기록(표본, 평가와 고친 답, 입력 기록)을 모두 지웁니다(TR-13). 학습 데이터 창이 부릅니다.
 * @module app/api/feedback/collected/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { clearCollectedRecords } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 모은 기록을 모두 지웁니다. 대화와 이미 만든 묶음은 남습니다. 묶음을 만드는 중에는 지우지 못합니다.
 * @returns {Promise<Response>} 지운 수
 */
export const DELETE = withLocalApi(async () => {
  return backendResultToResponse(await clearCollectedRecords(), getServerStrings());
});
