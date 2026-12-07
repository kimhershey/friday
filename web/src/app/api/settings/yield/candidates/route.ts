/**
 * @file route.ts
 * @description GET /api/settings/yield/candidates — 양보할 프로그램으로 고를 만한, 지금 켜져 있는 프로그램을 알립니다. 설정 창의 운영 모드 탭이 부릅니다.
 * @module app/api/settings/yield/candidates/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchYieldCandidates } from "@/features/settings/services/yieldSettingsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 고를 만한 프로그램을 답합니다. 호스트 에이전트가 없으면 빈 목록입니다.
 * @returns {Promise<Response>} 실행 파일의 이름들
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchYieldCandidates(), getServerStrings());
});
