/**
 * @file route.ts
 * @description PUT /api/settings/window-positions/{창} — 떠 있는 창 하나를 옮긴 자리를 기억합니다(UI-17).
 * @module app/api/settings/window-positions/[window]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { isWindowName, parseWindowPosition } from "@/features/hud/lib/windowPositions";
import { saveWindowPosition } from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/settings/window-positions/[window]">;

/**
 * 창 하나의 자리를 기억합니다. 아는 창과 올바른 자리만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 자리들
 */
export const PUT = withLocalApi<Context>(async (request, context) => {
  const { window: windowName } = await context.params;
  const position = parseWindowPosition(await readJsonObject(request));
  if (!isWindowName(windowName) || position === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(
    await saveWindowPosition(windowName, position),
    getServerStrings(),
  );
});
