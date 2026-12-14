/**
 * @file route.ts
 * @description GET /api/settings/window-shapes — 판마다 따로 띄운 창의 모양(접었는지, 끌어서 바꾼 크기)을 알립니다(UX-02).
 * @module app/api/settings/window-shapes/route
 *
 * 처음 모양으로 되돌리는 것은 `/api/settings/window-positions`의 DELETE가 함께 합니다.
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchWindowShapes } from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 따로 띄운 창의 모양을 답합니다.
 * @returns {Promise<Response>} 창의 이름마다의 모양
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchWindowShapes(), getServerStrings());
});
