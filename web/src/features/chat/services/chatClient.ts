/**
 * @file chatClient.ts
 * @description 브라우저가 웹 서버(BFF)의 대화 API를 부릅니다.
 * @module features/chat/services/chatClient
 */

import { isRecord, parseApiError } from "@/common/lib/apiError";
import {
  parseConversation,
  parseConversationMessages,
  readTurnEvents,
} from "@/features/chat/lib/turnStream";
import type {
  ChatResult,
  ConversationMessages,
  ConversationSummary,
  TurnEvent,
} from "@/features/chat/types/chat";

const CONVERSATIONS_API_PATH = "/api/conversations";
const JSON_HEADERS = { "Content-Type": "application/json" } as const;

/** 웹 서버에 닿지 못했거나 답의 모양이 다를 때의 오류 코드. */
export const REQUEST_FAILED_CODE = "request_failed";

/**
 * 오류 상태의 답에서 오류 코드를 읽습니다.
 * @param {Response} response - 웹 서버의 오류 답
 * @returns {Promise<string>} 오류 코드. 읽지 못하면 일반 실패 코드
 */
async function readErrorCode(response: Response): Promise<string> {
  try {
    return parseApiError(await response.json())?.code ?? REQUEST_FAILED_CODE;
  } catch {
    return REQUEST_FAILED_CODE;
  }
}

/**
 * 웹 서버에 요청하고 JSON 답을 받습니다. 통신 오류와 오류 상태는 오류 코드로 알립니다.
 * @param {string} path - API 경로
 * @param {RequestInit} init - 요청 설정
 * @returns {Promise<ChatResult<unknown>>} 답의 JSON 또는 오류 코드
 */
async function requestJson(path: string, init: RequestInit): Promise<ChatResult<unknown>> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", ...init });
  } catch {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  if (!response.ok) {
    return { ok: false, code: await readErrorCode(response) };
  }
  try {
    return { ok: true, value: await response.json() };
  } catch {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
}

/**
 * 가장 최근에 쓴 대화를 가져옵니다.
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ChatResult<ConversationSummary | null>>} 최근 대화. 대화가 하나도 없으면 null
 */
export async function requestLatestConversation(
  signal?: AbortSignal,
): Promise<ChatResult<ConversationSummary | null>> {
  const result = await requestJson(CONVERSATIONS_API_PATH, { signal });
  if (!result.ok) {
    return result;
  }
  const items = isRecord(result.value) ? result.value.items : null;
  if (!Array.isArray(items)) {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  if (items.length === 0) {
    return { ok: true, value: null };
  }
  const conversation = parseConversation(items[0]);
  if (conversation === null) {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  return { ok: true, value: conversation };
}

/**
 * 빈 대화를 만듭니다.
 * @returns {Promise<ChatResult<ConversationSummary>>} 만든 대화
 */
export async function requestNewConversation(): Promise<ChatResult<ConversationSummary>> {
  const result = await requestJson(CONVERSATIONS_API_PATH, { method: "POST" });
  if (!result.ok) {
    return result;
  }
  const conversation = parseConversation(result.value);
  if (conversation === null) {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  return { ok: true, value: conversation };
}

/**
 * 대화의 메시지를 가져옵니다.
 * @param {string} conversationId - 대화 번호
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ChatResult<ConversationMessages>>} 대화와 메시지
 */
export async function requestMessages(
  conversationId: string,
  signal?: AbortSignal,
): Promise<ChatResult<ConversationMessages>> {
  const path = `${CONVERSATIONS_API_PATH}/${encodeURIComponent(conversationId)}/messages`;
  const result = await requestJson(path, { signal });
  if (!result.ok) {
    return result;
  }
  const parsed = parseConversationMessages(result.value);
  if (parsed === null) {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  return { ok: true, value: parsed };
}

/**
 * 사용자의 말을 보내고 답의 사건을 차례로 받습니다.
 * @param {string} conversationId - 대화 번호
 * @param {string} text - 사용자의 말
 * @param {AbortSignal} signal - 정지를 누르면 켜지는 신호
 * @returns {Promise<ChatResult<AsyncGenerator<TurnEvent>>>} 답의 사건. 열지 못했으면 오류 코드
 */
export async function requestTurn(
  conversationId: string,
  text: string,
  signal: AbortSignal,
): Promise<ChatResult<AsyncGenerator<TurnEvent>>> {
  const path = `${CONVERSATIONS_API_PATH}/${encodeURIComponent(conversationId)}/turns`;
  let response: Response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ text }),
      cache: "no-store",
      signal,
    });
  } catch {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  if (!response.ok) {
    return { ok: false, code: await readErrorCode(response) };
  }
  if (response.body === null) {
    return { ok: false, code: REQUEST_FAILED_CODE };
  }
  return { ok: true, value: readTurnEvents(response.body) };
}
