/**
 * @file route.ts
 * @description GET /api/settings/yield — GPU를 양보하는 규칙을 알립니다. PUT — 양보하는 방식이나 양보할 프로그램을 바꿉니다. 설정 창의 운영 모드 탭이 부릅니다.
 * @module app/api/settings/yield/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeYieldPatch } from "@/features/settings/lib/yieldSettings";
import {
  fetchYieldSettings,
  saveYieldSettings,
} from "@/features/settings/services/yieldSettingsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 양보하는 규칙을 답합니다.
 * @returns {Promise<Response>} 양보하는 방식과 양보할 프로그램
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchYieldSettings(), getServerStrings());
});

/**
 * 양보하는 규칙에서 적은 항목만 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 확인합니다.
 * @returns {Promise<Response>} 바뀐 규칙
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeYieldPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveYieldSettings(patch), getServerStrings());
});
