/**
 * @file route.ts
 * @description GET /api/settings/profile — 프라이데이가 사용자를 부르는 이름을 알립니다. PUT — 그 이름을 바꿉니다. 설정 창의 시스템 탭과 첫 설정 화면이 부릅니다.
 * @module app/api/settings/profile/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeUserProfileBody } from "@/features/settings/lib/userProfile";
import { fetchUserProfile, saveUserProfile } from "@/features/settings/services/userProfileServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 사용자 정보를 답합니다.
 * @returns {Promise<Response>} 부르는 이름
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchUserProfile(), getServerStrings());
});

/**
 * 부르는 이름을 바꿉니다. 이름만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바뀐 사용자 정보
 */
export const PUT = withLocalApi(async (request) => {
  const body = sanitizeUserProfileBody(await readJsonObject(request));
  if (body === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveUserProfile(body), getServerStrings());
});
