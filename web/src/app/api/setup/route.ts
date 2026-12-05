/**
 * @file route.ts
 * @description GET /api/setup — 첫 설정을 마쳤는지와 이 PC의 점검, 모델의 상태를 알립니다. 첫 설정 화면이 부릅니다.
 * @module app/api/setup/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchSetup } from "@/features/first-run/services/setupServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 첫 설정의 상태를 답합니다.
 * @returns {Promise<Response>} 첫 설정의 상태
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchSetup(), getServerStrings());
});
