/**
 * @file route.ts
 * @description GET /api/settings/display — 전체 화면 프로그램 위에 띄울지, 화면 캡처에 넣을지, 마크를 띄울 모니터를 알립니다. PUT — 그 값을 바꿉니다. 설정 창의 화면 탭이 부릅니다.
 * @module app/api/settings/display/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeDisplayOptionsPatch } from "@/features/settings/lib/displayOptions";
import {
  fetchDisplayOptions,
  saveDisplayOptions,
} from "@/features/settings/services/displayOptionsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 호스트 에이전트가 지금 쓰는 표시 창의 설정을 답합니다.
 * @returns {Promise<Response>} 표시 창의 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchDisplayOptions(), getServerStrings());
});

/**
 * 표시 창의 설정에서 적은 항목만 바꿉니다. 아는 항목만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바뀐 설정
 */
export const PUT = withLocalApi(async (request) => {
  const patch = sanitizeDisplayOptionsPatch(await readJsonObject(request));
  if (patch === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveDisplayOptions(patch), getServerStrings());
});
