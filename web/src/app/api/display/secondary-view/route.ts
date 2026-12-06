/**
 * @file route.ts
 * @description PUT /api/display/secondary-view — 보조 모니터에 띄울 것(작업과 활동 기록, 조작 중인 창의 표시만, 띄우지 않음)을 바꿉니다.
 * @module app/api/display/secondary-view/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import {
  InvalidRequestError,
  readJsonObject,
  requireOneOf,
  withLocalApi,
} from "@/common/server/localApi";
import { saveSecondaryView } from "@/features/voice-status/services/voiceStatusServer";
import { SECONDARY_VIEWS } from "@/features/voice-status/types/voiceStatus";
import { getServerStrings } from "@/i18n/server";

export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  if (typeof body.view !== "string") {
    throw new InvalidRequestError();
  }
  const view = requireOneOf(body.view, SECONDARY_VIEWS);
  return backendResultToResponse(await saveSecondaryView(view), getServerStrings());
});
