/**
 * @file route.ts
 * @description PATCH /api/conversations/{번호} — 대화를 기록하지 않는 대화로 정하거나 되돌립니다.
 * @module app/api/conversations/[conversationId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { setConversationRecording } from "@/features/feedback/services/feedbackServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/conversations/[conversationId]">;

/**
 * 대화를 학습 데이터로 모아도 되는지를 바꿉니다.
 * @returns {Promise<Response>} 바뀐 대화
 */
export const PATCH = withLocalApi<Context>(async (request, context) => {
  const { conversationId } = await context.params;
  const body = await readJsonObject(request);
  const result = await setConversationRecording(requireUuid(conversationId), body);
  return backendResultToResponse(result, getServerStrings());
});
