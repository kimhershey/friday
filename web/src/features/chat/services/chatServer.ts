/**
 * @file chatServer.ts
 * @description 웹 서버 쪽에서 백엔드의 대화 API(IF-02)를 부릅니다.
 * @module features/chat/services/chatServer
 */

import "server-only";

import { openBackendStream, requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult, BackendStreamResult } from "@/common/types/backend";

const CONVERSATIONS_PATH = "/conversations";
const LATEST_LIMIT = 1;

/**
 * 가장 최근에 쓴 대화 하나를 묻습니다.
 * @returns {Promise<BackendResult>} 대화 목록(한 건)
 */
export function fetchLatestConversation(): Promise<BackendResult> {
  return requestBackendJson("GET", `${CONVERSATIONS_PATH}?limit=${LATEST_LIMIT}`);
}

/**
 * 빈 대화를 만듭니다.
 * @returns {Promise<BackendResult>} 만든 대화
 */
export function createConversation(): Promise<BackendResult> {
  return requestBackendJson("POST", CONVERSATIONS_PATH);
}

/**
 * 대화의 메시지를 묻습니다.
 * @param {string} conversationId - 확인된 대화 번호
 * @returns {Promise<BackendResult>} 대화와 메시지 목록
 */
export function fetchMessages(conversationId: string): Promise<BackendResult> {
  return requestBackendJson("GET", `${CONVERSATIONS_PATH}/${conversationId}/messages`);
}

/**
 * 사용자의 말을 보내고 답의 스트림을 엽니다.
 * @param {string} conversationId - 확인된 대화 번호
 * @param {string} text - 사용자의 말
 * @param {AbortSignal} signal - 브라우저가 연결을 끊었을 때 켜지는 신호
 * @returns {Promise<BackendStreamResult>} 답의 스트림
 */
export function openTurnStream(
  conversationId: string,
  text: string,
  signal: AbortSignal,
): Promise<BackendStreamResult> {
  const body = { text, channel: "screen" };
  return openBackendStream(`${CONVERSATIONS_PATH}/${conversationId}/turns`, body, signal);
}
