/**
 * @file route.ts
 * @description GET /api/conversations/{번호}/messages — 대화의 메시지를 알립니다.
 * @module app/api/conversations/[conversationId]/messages/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { fetchMessages } from "@/features/chat/services/chatServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/conversations/[conversationId]/messages">;

/**
 * 대화의 메시지를 답합니다.
 * @returns {Promise<Response>} 대화와 메시지 목록
 */
export const GET = withLocalApi<Context>(async (_request, context) => {
  const { conversationId } = await context.params;
  const result = await fetchMessages(requireUuid(conversationId));
  return backendResultToResponse(result, getServerStrings());
});
