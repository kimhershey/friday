/**
 * @file route.ts
 * @description GET /api/settings/ui — 화면 설정(테마, 표시 언어)을 알립니다. PUT — 적은 항목만 바꿉니다.
 * @module app/api/settings/ui/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { fetchUiSettings, saveUiSettings } from "@/common/server/uiSettings";
import { sanitizeUiSettingsPatch } from "@/common/theme/uiSettings";
import { getServerStrings } from "@/i18n/server";

/**
 * 화면 설정을 답합니다.
 * @returns {Promise<Response>} 화면 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchUiSettings(), getServerStrings());
});

/**
 * 화면 설정에서 적은 항목만 바꿉니다. 아는 항목과 올바른 값만 백엔드로 넘깁니다.
 * @returns {Promise<Response>} 바뀐 화면 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeUiSettingsPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveUiSettings(patch), getServerStrings());
});
