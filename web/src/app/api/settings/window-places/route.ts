/**
 * @file route.ts
 * @description GET /api/settings/window-places — 판마다 따로 띄운 창을 옮긴 자리를 알립니다(UX-02).
 * @module app/api/settings/window-places/route
 *
 * 처음 자리로 되돌리는 것은 `/api/settings/window-positions`의 DELETE가 함께 합니다.
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchWindowPlaces } from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 따로 띄운 창을 옮긴 자리를 답합니다.
 * @returns {Promise<Response>} 창의 이름마다의 자리
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchWindowPlaces(), getServerStrings());
});
