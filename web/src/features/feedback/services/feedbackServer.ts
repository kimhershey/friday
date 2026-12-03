/**
 * @file feedbackServer.ts
 * @description 웹 서버 쪽에서 백엔드의 피드백 API(IF-02)를 부릅니다.
 * @module features/feedback/services/feedbackServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

/**
 * 대화의 답마다 지금 남아 있는 피드백을 묻습니다.
 * @param {string} conversationId - 확인된 대화 번호
 * @returns {Promise<BackendResult>} 피드백 목록과 수집 여부
 */
export function fetchConversationFeedback(conversationId: string): Promise<BackendResult> {
  return requestBackendJson("GET", `/conversations/${conversationId}/feedback`);
}

/**
 * 답 하나에 평가나 고친 답을 남깁니다.
 * @param {string} messageId - 확인된 답의 번호
 * @param {Record<string, unknown>} body - 평가, 점수, 고친 답 가운데 하나와 이유
 * @returns {Promise<BackendResult>} 남긴 피드백
 */
export function leaveFeedback(
  messageId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("POST", `/messages/${messageId}/feedback`, { body });
}

/**
 * 답 하나에 남긴 피드백을 거둡니다.
 * @param {string} messageId - 확인된 답의 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function withdrawFeedback(messageId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `/messages/${messageId}/feedback`);
}

/**
 * 대화를 기록하지 않는 대화로 정하거나 되돌립니다.
 * @param {string} conversationId - 확인된 대화 번호
 * @param {Record<string, unknown>} body - 기록해도 되는지
 * @returns {Promise<BackendResult>} 바뀐 대화
 */
export function setConversationRecording(
  conversationId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PATCH", `/conversations/${conversationId}`, { body });
}
