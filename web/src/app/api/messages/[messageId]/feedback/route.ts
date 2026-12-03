/**
 * @file route.ts
 * @description POST /api/messages/{번호}/feedback — 답에 평가나 고친 답을 남깁니다. DELETE — 남긴 것을 거둡니다.
 * @module app/api/messages/[messageId]/feedback/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { leaveFeedback, withdrawFeedback } from "@/features/feedback/services/feedbackServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/messages/[messageId]/feedback">;

/**
 * 답 하나에 평가나 고친 답을 남깁니다.
 * @returns {Promise<Response>} 남긴 피드백
 */
export const POST = withLocalApi<Context>(async (request, context) => {
  const { messageId } = await context.params;
  const body = await readJsonObject(request);
  const result = await leaveFeedback(requireUuid(messageId), body);
  return backendResultToResponse(result, getServerStrings());
});

/**
 * 답 하나에 남긴 피드백을 거둡니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { messageId } = await context.params;
  const result = await withdrawFeedback(requireUuid(messageId));
  return backendResultToResponse(result, getServerStrings());
});
