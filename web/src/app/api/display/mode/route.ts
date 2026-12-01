/**
 * @file route.ts
 * @description PUT /api/display/mode — 프라이데이 화면의 모드(최소화·음성, 최대화)를 바꿉니다.
 * @module app/api/display/mode/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import {
  InvalidRequestError,
  readJsonObject,
  requireOneOf,
  withLocalApi,
} from "@/common/server/localApi";
import { saveScreenMode } from "@/features/voice-status/services/voiceStatusServer";
import { SCREEN_MODES } from "@/features/voice-status/types/voiceStatus";
import { getServerStrings } from "@/i18n/server";

/**
 * 화면 모드를 바꿉니다.
 * @returns {Promise<Response>} 바꾼 뒤의 화면 표시 상태
 */
export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  if (typeof body.mode !== "string") {
    throw new InvalidRequestError();
  }
  const mode = requireOneOf(body.mode, SCREEN_MODES);
  return backendResultToResponse(await saveScreenMode(mode), getServerStrings());
});
