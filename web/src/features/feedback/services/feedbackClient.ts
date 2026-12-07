/**
 * @file feedbackClient.ts
 * @description 브라우저가 웹 서버(BFF)의 피드백 API를 부릅니다.
 * @module features/feedback/services/feedbackClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseAnswerFeedback, parseFeedbackBoard } from "@/features/feedback/lib/feedbackParse";
import type {
  AnswerFeedback,
  FeedbackBoard,
  FeedbackDraft,
} from "@/features/feedback/types/feedback";

/**
 * 답 하나의 피드백 API 경로를 만듭니다.
 * @param {string} messageId - 답의 번호
 * @returns {string} API 경로
 */
function messageFeedbackPath(messageId: string): string {
  return `/api/messages/${encodeURIComponent(messageId)}/feedback`;
}

/**
 * 새로 남길 피드백을 API의 모양으로 바꿉니다.
 * @param {FeedbackDraft} draft - 평가이거나 고친 답
 * @returns {Record<string, unknown>} 요청의 본문
 */
function toBody(draft: FeedbackDraft): Record<string, unknown> {
  if ("correctedText" in draft) {
    const body: Record<string, unknown> = {
      corrected_text: draft.correctedText,
      reason_tags: draft.reasonTags,
    };
    // 올바른 도구 호출은 적었을 때만 보냅니다.
    if (draft.correctedToolCall !== null) {
      body.corrected_tool_call = draft.correctedToolCall;
    }
    return body;
  }
  return { rating: draft.rating, reason_tags: draft.reasonTags };
}

/**
 * 대화의 답마다 지금 남아 있는 피드백을 가져옵니다.
 * @param {string} conversationId - 대화 번호
 * @param {AbortSignal} [signal] - 요청을 거둘 때 쓰는 신호
 * @returns {Promise<ApiResult<FeedbackBoard>>} 피드백 목록과 수집 여부
 */
export async function requestConversationFeedback(
  conversationId: string,
  signal?: AbortSignal,
): Promise<ApiResult<FeedbackBoard>> {
  const path = `/api/conversations/${encodeURIComponent(conversationId)}/feedback`;
  return parseResult(await requestJson(path, { signal }), parseFeedbackBoard);
}

/**
 * 답 하나에 평가나 고친 답을 남깁니다.
 * @param {string} messageId - 답의 번호
 * @param {FeedbackDraft} draft - 평가이거나 고친 답
 * @returns {Promise<ApiResult<AnswerFeedback>>} 남긴 피드백 또는 오류 코드
 */
export async function requestFeedbackLeave(
  messageId: string,
  draft: FeedbackDraft,
): Promise<ApiResult<AnswerFeedback>> {
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(toBody(draft)) };
  return parseResult(await requestJson(messageFeedbackPath(messageId), init), parseAnswerFeedback);
}

/**
 * 답 하나에 남긴 피드백을 거둡니다.
 * @param {string} messageId - 답의 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestFeedbackWithdraw(messageId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(messageFeedbackPath(messageId), { method: "DELETE" }));
}

/**
 * 대화를 기록하지 않는 대화로 정하거나 되돌립니다.
 * @param {string} conversationId - 대화 번호
 * @param {boolean} isRecorded - 학습 데이터로 모아도 되는지
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestRecordingChange(
  conversationId: string,
  isRecorded: boolean,
): Promise<ApiResult<null>> {
  const path = `/api/conversations/${encodeURIComponent(conversationId)}`;
  const init = {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({ recorded: isRecorded }),
  };
  return discardValue(await requestJson(path, init));
}
