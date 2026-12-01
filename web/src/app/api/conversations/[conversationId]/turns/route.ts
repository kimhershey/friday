/**
 * @file route.ts
 * @description POST /api/conversations/{번호}/turns — 사용자의 말을 받아 답을 사건 스트림으로 전합니다.
 * @module app/api/conversations/[conversationId]/turns/route
 *
 * 답은 백엔드가 만드는 대로 그대로 흘려보냅니다. 브라우저가 연결을 끊으면(정지) 백엔드로 가는
 * 연결도 끊겨 생성이 멈춥니다.
 */

import { backendRejection, backendUnreachable } from "@/common/server/apiResponse";
import {
  InvalidRequestError,
  readJsonObject,
  requireUuid,
  withLocalApi,
} from "@/common/server/localApi";
import { openTurnStream } from "@/features/chat/services/chatServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/conversations/[conversationId]/turns">;

const STREAM_HEADERS = {
  "Content-Type": "text/event-stream; charset=utf-8",
  "Cache-Control": "no-store",
  "X-Accel-Buffering": "no",
} as const;

/**
 * 사용자의 말을 백엔드에 넘기고 답의 스트림을 그대로 전합니다.
 * @returns {Promise<Response>} 사건 스트림. 열지 못했으면 JSON 오류
 */
export const POST = withLocalApi<Context>(async (request, context) => {
  const strings = getServerStrings();
  const { conversationId } = await context.params;
  const body = await readJsonObject(request);
  const hasText = typeof body.text === "string" && body.text.trim() !== "";
  if (!hasText) {
    throw new InvalidRequestError();
  }

  const result = await openTurnStream(requireUuid(conversationId), body.text as string, request.signal);
  if (result.kind === "unreachable") {
    return backendUnreachable(strings);
  }
  if (result.kind === "rejected") {
    return backendRejection(result, strings);
  }
  return new Response(result.body, { headers: STREAM_HEADERS });
});
