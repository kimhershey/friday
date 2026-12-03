/**
 * @file route.ts
 * @description GET /api/feedback/settings — 피드백을 모으는 중인지 알립니다. PUT — 모을지를 바꿉니다. 학습 데이터 창이 부릅니다.
 * @module app/api/feedback/settings/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import {
  fetchFeedbackSettings,
  saveFeedbackSettings,
} from "@/features/feedback/services/sampleServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 피드백 설정(대화와 피드백 모으기)을 답합니다.
 * @returns {Promise<Response>} 피드백 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchFeedbackSettings(), getServerStrings());
});

/**
 * 피드백을 모을지를 바꿉니다. 이미 모은 것은 그대로 둡니다.
 * @returns {Promise<Response>} 바뀐 피드백 설정
 */
export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await saveFeedbackSettings(body), getServerStrings());
});
