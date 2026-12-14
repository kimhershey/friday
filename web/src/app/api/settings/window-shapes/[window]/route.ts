/**
 * @file route.ts
 * @description PUT /api/settings/window-shapes/[window] — 따로 띄운 창 하나를 접었는지와 바꾼 크기를 기억합니다(UX-02).
 * @module app/api/settings/window-shapes/[window]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { isShapedWindowName, parseWindowShape } from "@/features/hud/lib/windowShapes";
import { saveWindowShape } from "@/features/hud/services/windowPositionsServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/settings/window-shapes/[window]">;

/**
 * 창 하나의 모양을 기억합니다. 아는 창과 올바른 모양만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 모양들
 */
export const PUT = withLocalApi<Context>(async (request, context) => {
  const { window: windowName } = await context.params;
  const shape = parseWindowShape(await readJsonObject(request));
  if (!isShapedWindowName(windowName) || shape === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveWindowShape(windowName, shape), getServerStrings());
});
