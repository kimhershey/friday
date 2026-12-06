/**
 * @file route.ts
 * @description GET /api/settings/listening — 호출어 감도, 대답한 뒤 이어서 듣는 시간, 말하는 동안 다른 소리를 낮출지를 알립니다. PUT — 그 값을 바꿉니다. 설정 창의 음성 탭이 부릅니다.
 * @module app/api/settings/listening/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeListeningPatch } from "@/features/settings/lib/listening";
import {
  fetchListeningSettings,
  saveListeningSettings,
} from "@/features/settings/services/listeningServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 호스트 에이전트가 지금 쓰는 듣기 설정을 답합니다.
 * @returns {Promise<Response>} 듣기 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchListeningSettings(), getServerStrings());
});

/**
 * 듣기 설정에서 적은 항목만 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바뀐 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeListeningPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveListeningSettings(patch), getServerStrings());
});
