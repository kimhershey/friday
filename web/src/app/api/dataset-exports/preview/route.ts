/**
 * @file route.ts
 * @description GET /api/dataset-exports/preview — 확정한 표본에서 가릴 곳을 찾은 미리 보기를 알립니다. 학습 데이터 창이 부릅니다.
 * @module app/api/dataset-exports/preview/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchExportPreview } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 묶음에 적힐 모습과 가릴 곳의 수를 답합니다. 가린 부분의 원래 글은 들어 있지 않습니다.
 * @returns {Promise<Response>} 미리 보기
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchExportPreview(), getServerStrings());
});
