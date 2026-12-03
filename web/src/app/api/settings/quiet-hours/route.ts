/**
 * @file route.ts
 * @description GET /api/settings/quiet-hours — 조용한 시간 설정을 알립니다. PUT — 쓰는지, 시작과 끝, 이 시간에 소리를 내는 것을 바꿉니다. 설정 창의 조용한 시간 탭이 부릅니다.
 * @module app/api/settings/quiet-hours/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeQuietHoursPatch } from "@/features/settings/lib/quietHours";
import { fetchQuietHours, saveQuietHours } from "@/features/settings/services/quietHoursServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 조용한 시간 설정을 답합니다.
 * @returns {Promise<Response>} 조용한 시간 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchQuietHours(), getServerStrings());
});

/**
 * 조용한 시간 설정에서 적은 항목만 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바뀐 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeQuietHoursPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveQuietHours(patch), getServerStrings());
});
