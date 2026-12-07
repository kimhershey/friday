/**
 * @file feedbackParse.ts
 * @description 웹 서버가 준 피드백의 모양을 확인해 읽습니다.
 * @module features/feedback/lib/feedbackParse
 */

import { isRecord } from "@/common/lib/apiError";
import { parseCorrectedToolCall } from "@/features/feedback/lib/correctedTool";
import {
  FEEDBACK_KINDS,
  REASON_TAGS,
  type AnswerFeedback,
  type FeedbackBoard,
  type FeedbackKind,
  type ReasonTag,
} from "@/features/feedback/types/feedback";

/**
 * 값이 정해진 낱말 가운데 하나인지 확인합니다.
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 목록에 있으면 true
 */
function isOneOf<T extends string>(allowed: readonly T[], value: unknown): value is T {
  return allowed.some((item) => item === value);
}

/**
 * 이유 태그의 목록을 읽습니다. 모르는 태그는 버립니다.
 * @param {unknown} data - 태그 목록의 JSON
 * @returns {ReasonTag[]} 아는 태그만 담은 목록
 */
function parseReasonTags(data: unknown): ReasonTag[] {
  if (!Array.isArray(data)) {
    return [];
  }
  return data.filter((tag): tag is ReasonTag => isOneOf<ReasonTag>(REASON_TAGS, tag));
}

/**
 * 답 하나의 피드백을 읽습니다.
 * @param {unknown} data - 피드백의 JSON
 * @returns {AnswerFeedback | null} 읽은 피드백. 모양이 다르면 null
 */
export function parseAnswerFeedback(data: unknown): AnswerFeedback | null {
  if (!isRecord(data)) {
    return null;
  }
  const { message_id: messageId, score } = data;
  const kind: unknown = data.kind;
  if (typeof messageId !== "string" || typeof score !== "number") {
    return null;
  }
  if (!isOneOf<FeedbackKind>(FEEDBACK_KINDS, kind)) {
    return null;
  }
  return {
    messageId,
    kind,
    score,
    correctedText: typeof data.corrected_text === "string" ? data.corrected_text : null,
    correctedToolCall: parseCorrectedToolCall(data.corrected_tool_call),
    reasonTags: parseReasonTags(data.reason_tags),
  };
}

/**
 * 대화 하나의 피드백을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 피드백 목록의 JSON
 * @returns {FeedbackBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseFeedbackBoard(data: unknown): FeedbackBoard | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const { collection, recorded } = data;
  if (typeof collection !== "boolean" || typeof recorded !== "boolean") {
    return null;
  }
  const items: AnswerFeedback[] = [];
  for (const entry of data.items) {
    const item = parseAnswerFeedback(entry);
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return { items, isCollecting: collection, isRecorded: recorded };
}
