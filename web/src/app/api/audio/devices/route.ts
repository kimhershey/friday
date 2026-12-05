/**
 * @file route.ts
 * @description GET /api/audio/devices — 소리 장치의 목록과 고른 장치, 마이크의 상태를 알립니다. PUT — 쓸 장치를 바꿉니다. 첫 설정 화면의 마이크와 스피커 단계가 부릅니다.
 * @module app/api/audio/devices/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeAudioSelection } from "@/features/first-run/lib/audioParse";
import { fetchAudioDevices, saveAudioDevices } from "@/features/first-run/services/audioServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 소리 장치의 상태를 답합니다.
 * @returns {Promise<Response>} 소리 장치의 상태
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchAudioDevices(), getServerStrings());
});

/**
 * 쓸 장치를 바꿉니다. 아는 항목만 백엔드로 넘기고, 장치가 있는지는 호스트 에이전트가 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 상태
 */
export const PUT = withLocalApi(async (request) => {
  const selection = sanitizeAudioSelection(await readJsonObject(request));
  if (selection === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveAudioDevices(selection), getServerStrings());
});
