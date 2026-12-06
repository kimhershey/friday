/**
 * @file sampleParse.ts
 * @description 웹 서버가 준 학습 표본과 수집 설정의 모양을 확인해 읽습니다.
 * @module features/feedback/lib/sampleParse
 */

import { isRecord } from "@/common/lib/apiError";
import { parseCorrectedToolCall } from "@/features/feedback/lib/correctedTool";
import { FEEDBACK_KINDS, REASON_TAGS, type ReasonTag } from "@/features/feedback/types/feedback";
import {
  AUTO_SIGNALS,
  EXCLUSION_REASONS,
  SAMPLE_STATUSES,
  SCORE_ORIGINS,
  type AutoSignal,
  type ExclusionReason,
  type FeedbackSwitches,
  type SampleBoard,
  type SampleCounts,
  type TrainingSample,
} from "@/features/feedback/types/sample";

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
 * 제외한 까닭을 읽습니다. 모르는 까닭은 없는 것으로 봅니다.
 * @param {unknown} data - 까닭의 JSON
 * @returns {ExclusionReason | null} 까닭. 없으면 null
 */
function parseExclusionReason(data: unknown): ExclusionReason | null {
  return isOneOf<ExclusionReason>(EXCLUSION_REASONS, data) ? data : null;
}

/**
 * 자동 신호의 목록을 읽습니다. 모르는 신호는 버립니다.
 * @param {unknown} data - 신호 목록의 JSON
 * @returns {AutoSignal[]} 아는 신호만 담은 목록
 */
function parseSignals(data: unknown): AutoSignal[] {
  if (!Array.isArray(data)) {
    return [];
  }
  return data.filter((signal): signal is AutoSignal => isOneOf<AutoSignal>(AUTO_SIGNALS, signal));
}

/**
 * 학습 표본 하나를 읽습니다.
 * @param {unknown} data - 표본의 JSON
 * @returns {TrainingSample | null} 읽은 표본. 모양이 다르면 null
 */
export function parseTrainingSample(data: unknown): TrainingSample | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, score, question, answer } = data;
  const status: unknown = data.status;
  const origin: unknown = data.origin;
  const kind: unknown = data.kind;
  const answeredAt: unknown = data.answered_at;
  const updatedAt: unknown = data.updated_at;
  const autoScore: unknown = data.auto_score;
  const autoOrigin: unknown = data.auto_origin;

  // 글과 숫자의 모양을 먼저 봅니다.
  if (typeof id !== "string" || typeof score !== "number") {
    return null;
  }
  if (typeof question !== "string" || typeof answer !== "string") {
    return null;
  }
  if (typeof answeredAt !== "string" || typeof updatedAt !== "string") {
    return null;
  }
  // 낱말은 아는 것만 받습니다.
  if (!isOneOf(SAMPLE_STATUSES, status) || !isOneOf(SCORE_ORIGINS, origin)) {
    return null;
  }
  if (!isOneOf(FEEDBACK_KINDS, kind)) {
    return null;
  }
  return {
    id,
    status,
    score,
    origin,
    kind,
    question,
    answer,
    correctedText: typeof data.corrected_text === "string" ? data.corrected_text : null,
    correctedToolCall: parseCorrectedToolCall(data.corrected_tool_call),
    reasonTags: parseReasonTags(data.reason_tags),
    needsReview: data.needs_review === true,
    canConfirm: data.can_confirm === true,
    exclusionReason: parseExclusionReason(data.exclusion_reason),
    signals: parseSignals(data.signals),
    autoScore: typeof autoScore === "number" ? autoScore : null,
    autoOrigin: isOneOf(SCORE_ORIGINS, autoOrigin) ? autoOrigin : null,
    judgeReason: typeof data.judge_reason === "string" ? data.judge_reason : null,
    answeredAt,
    updatedAt,
  };
}

/**
 * 상태마다의 수를 읽습니다.
 * @param {unknown} data - 수의 JSON
 * @returns {SampleCounts | null} 읽은 수. 하나라도 숫자가 아니면 null
 */
function parseCounts(data: unknown): SampleCounts | null {
  if (!isRecord(data)) {
    return null;
  }
  const { candidate, confirmed, excluded } = data;
  const evalCount: unknown = data.eval;
  if (typeof candidate !== "number" || typeof confirmed !== "number") {
    return null;
  }
  if (typeof excluded !== "number" || typeof evalCount !== "number") {
    return null;
  }
  return { candidate, confirmed, excluded, eval: evalCount };
}

/**
 * 표본 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {SampleBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseSampleBoard(data: unknown): SampleBoard | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const counts = parseCounts(data.counts);
  if (counts === null) {
    return null;
  }
  const items: TrainingSample[] = [];
  for (const entry of data.items) {
    const item = parseTrainingSample(entry);
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return { items, counts };
}

/**
 * 피드백 설정에서 학습 데이터 창의 스위치 값을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {FeedbackSwitches | null} 모으는 중인지와 채점 모델을 쓰는지. 모양이 다르면 null
 */
export function parseFeedbackSwitches(data: unknown): FeedbackSwitches | null {
  if (!isRecord(data) || typeof data.collection !== "boolean") {
    return null;
  }
  return { isCollecting: data.collection, usesJudge: data.auto_judge === true };
}
