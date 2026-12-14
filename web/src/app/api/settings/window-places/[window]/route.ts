/**
 * @file route.ts
 * @description PUT /api/settings/window-places/{창} — 따로 띄운 창 하나를 옮긴 자리를 기억합니다(UX-02).
 * @module app/api/settings/window-places/[window]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { isPlacedWindowName, parseWindowPlace } from "@/features/hud/lib/windowPositions";
import { saveWindowPlace } from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/settings/window-places/[window]">;

/**
 * 창 하나의 자리를 기억합니다. 아는 창과 올바른 자리만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 자리들
 */
export const PUT = withLocalApi<Context>(async (request, context) => {
  const { window: windowName } = await context.params;
  const place = parseWindowPlace(await readJsonObject(request));
  if (!isPlacedWindowName(windowName) || place === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveWindowPlace(windowName, place), getServerStrings());
});
