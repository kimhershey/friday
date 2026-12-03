/**
 * @file route.ts
 * @description GET /api/settings/permissions — 권한 설정을 알립니다. PUT — 승인의 대답을 기다리는 시간이나 열어도 되는 내부 주소를 바꿉니다. 설정 창의 권한 탭이 부릅니다.
 * @module app/api/settings/permissions/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizePermissionPatch } from "@/features/settings/lib/permissionSettings";
import {
  fetchPermissionSettings,
  savePermissionSettings,
} from "@/features/settings/services/permissionSettingsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 권한 설정을 답합니다.
 * @returns {Promise<Response>} 권한 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchPermissionSettings(), getServerStrings());
});

/**
 * 권한 설정에서 적은 항목만 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 확인합니다.
 * @returns {Promise<Response>} 바뀐 권한 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizePermissionPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await savePermissionSettings(patch), getServerStrings());
});
