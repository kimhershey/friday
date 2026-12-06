/**
 * @file route.ts
 * @description GET /api/settings/voice-output — 프라이데이가 말하는 속도와 음량, 글로 물은 답도 읽을지를 알립니다. PUT — 적은 항목만 바꿉니다. 설정 창의 음성 탭이 부릅니다.
 * @module app/api/settings/voice-output/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeVoiceOutputPatch } from "@/features/settings/lib/voiceOutput";
import { fetchVoiceOutput, saveVoiceOutput } from "@/features/settings/services/voiceOutputServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 말하는 속도와 음량을 답합니다.
 * @returns {Promise<Response>} 말하는 방식의 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchVoiceOutput(), getServerStrings());
});

/**
 * 말하는 속도와 음량에서 적은 항목만 바꿉니다. 정해 둔 단계만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바뀐 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeVoiceOutputPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveVoiceOutput(patch), getServerStrings());
});
