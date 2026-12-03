/**
 * @file sampleParse.ts
 * @description 웹 서버가 준 학습 표본과 수집 설정의 모양을 확인해 읽습니다.
 * @module features/feedback/lib/sampleParse
 */

import { isRecord } from "@/common/lib/apiError";
import { FEEDBACK_KINDS, REASON_TAGS, type ReasonTag } from "@/features/feedback/types/feedback";
import {
  EXCLUSION_REASONS,
  SAMPLE_STATUSES,
  SCORE_ORIGINS,
  type ExclusionReason,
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
    reasonTags: parseReasonTags(data.reason_tags),
    needsReview: data.needs_review === true,
    canConfirm: data.can_confirm === true,
    exclusionReason: parseExclusionReason(data.exclusion_reason),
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
 * 피드백 설정에서 모으는 중인지를 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {boolean | null} 모으는 중인지. 모양이 다르면 null
 */
export function parseCollection(data: unknown): boolean | null {
  if (!isRecord(data) || typeof data.collection !== "boolean") {
    return null;
  }
  return data.collection;
}
