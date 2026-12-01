/**
 * @file route.ts
 * @description GET /api/conversations — 가장 최근 대화를 알립니다. POST — 빈 대화를 만듭니다.
 * @module app/api/conversations/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { createConversation, fetchLatestConversation } from "@/features/chat/services/chatServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 가장 최근에 쓴 대화를 답합니다. 대화 판이 열릴 때 이어 갈 대화를 찾는 데 씁니다.
 * @returns {Promise<Response>} 대화 목록(한 건 이하)
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchLatestConversation(), getServerStrings());
});

/**
 * 빈 대화를 만듭니다.
 * @returns {Promise<Response>} 만든 대화
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await createConversation(), getServerStrings());
});
