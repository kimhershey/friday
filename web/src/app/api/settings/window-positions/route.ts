/**
 * @file route.ts
 * @description GET /api/settings/window-positions — 떠 있는 창을 옮긴 자리를 알립니다. DELETE — 모든 창을 처음 자리로 되돌립니다(UI-17).
 * @module app/api/settings/window-positions/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import {
  clearWindowPositions,
  fetchWindowPositions,
} from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 기억해 둔 창의 자리를 답합니다.
 * @returns {Promise<Response>} 창마다의 자리
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchWindowPositions(), getServerStrings());
});

/**
 * 기억해 둔 자리를 모두 지웁니다. 주 화면의 설정 창이 부릅니다.
 * @returns {Promise<Response>} 빈 자리들
 */
export const DELETE = withLocalApi(async () => {
  return backendResultToResponse(await clearWindowPositions(), getServerStrings());
});
