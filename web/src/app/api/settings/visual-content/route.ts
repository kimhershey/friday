/**
 * @file route.ts
 * @description GET /api/settings/visual-content — 말로 주고받다가 눈으로 봐야 할 내용이 생겼을 때 할 일(최대화 모드로 바꿔 보여 줌, 모드는 두고 말로 알림)을 알립니다. PUT — 그 값을 바꿉니다. 설정 창의 화면 탭이 부릅니다.
 * @module app/api/settings/visual-content/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import {
  InvalidRequestError,
  readJsonObject,
  requireOneOf,
  withLocalApi,
} from "@/common/server/localApi";
import {
  fetchVisualContent,
  saveVisualContent,
} from "@/features/settings/services/visualContentServer";
import { VISUAL_CONTENT_ACTIONS } from "@/features/settings/types/visualContent";
import { getServerStrings } from "@/i18n/server";

/**
 * 고른 할 일을 답합니다.
 * @returns {Promise<Response>} 눈으로 봐야 할 내용이 생겼을 때 할 일
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchVisualContent(), getServerStrings());
});

/**
 * 할 일을 바꿉니다. 아는 낱말만 백엔드로 넘깁니다.
 * @returns {Promise<Response>} 바뀐 할 일
 */
export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  if (typeof body.action !== "string") {
    throw new InvalidRequestError();
  }
  const action = requireOneOf(body.action, VISUAL_CONTENT_ACTIONS);
  return backendResultToResponse(await saveVisualContent(action), getServerStrings());
});
