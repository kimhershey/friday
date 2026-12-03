/**
 * @file route.ts
 * @description GET /api/conversations/{번호}/feedback — 대화의 답마다 남아 있는 평가와 고친 답을 알립니다.
 * @module app/api/conversations/[conversationId]/feedback/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { fetchConversationFeedback } from "@/features/feedback/services/feedbackServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/conversations/[conversationId]/feedback">;

/**
 * 대화의 피드백을 답합니다.
 * @returns {Promise<Response>} 피드백 목록과 수집 여부
 */
export const GET = withLocalApi<Context>(async (_request, context) => {
  const { conversationId } = await context.params;
  const result = await fetchConversationFeedback(requireUuid(conversationId));
  return backendResultToResponse(result, getServerStrings());
});
