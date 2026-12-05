/**
 * @file route.ts
 * @description POST /api/setup/complete — 첫 설정을 마쳤다고 적습니다. 첫 설정 화면의 시작 단추가 부릅니다.
 * @module app/api/setup/complete/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { completeSetup } from "@/features/first-run/services/setupServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 첫 설정을 마쳤다고 적고, 적은 뒤의 상태를 답합니다.
 * @returns {Promise<Response>} 첫 설정의 상태
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await completeSetup(), getServerStrings());
});
