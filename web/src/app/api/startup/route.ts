/**
 * @file route.ts
 * @description GET /api/startup — 자동 시작, 깨우기 타이머, 자동 로그인의 상태와 시작할 때의 모드를 알립니다. PUT — 적은 설정을 바꿉니다. 첫 설정 화면의 자동 시작 단계가 부릅니다.
 * @module app/api/startup/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeStartupBody } from "@/features/first-run/lib/startupParse";
import { fetchStartup, saveStartup } from "@/features/first-run/services/startupServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 자동 시작의 상태를 답합니다.
 * @returns {Promise<Response>} 자동 시작의 상태
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchStartup(), getServerStrings());
});

/**
 * 적은 설정을 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 상태
 */
export const PUT = withLocalApi(async (request) => {
  const body = sanitizeStartupBody(await readJsonObject(request));
  if (body === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveStartup(body), getServerStrings());
});
