/**
 * @file exportParse.ts
 * @description 웹 서버가 준 내보내기 미리 보기와 가릴 문구의 모양을 확인해 읽습니다.
 * @module features/feedback/lib/exportParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MASK_KINDS,
  type ClearedRecords,
  type ExportPreview,
  type MaskKind,
  type MaskSegment,
  type PreviewItem,
} from "@/features/feedback/types/export";

/**
 * 값이 아는 종류인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 가린 것의 종류면 true
 */
function isMaskKind(value: unknown): value is MaskKind {
  return MASK_KINDS.some((kind) => kind === value);
}

/**
 * 가린 글의 토막들을 읽습니다.
 * @param {unknown} data - 토막 목록의 JSON
 * @returns {MaskSegment[] | null} 읽은 토막들. 모양이 다르면 null
 */
function parseSegments(data: unknown): MaskSegment[] | null {
  if (!Array.isArray(data)) {
    return null;
  }
  const segments: MaskSegment[] = [];
  for (const entry of data) {
    if (!isRecord(entry) || typeof entry.text !== "string") {
      return null;
    }
    const mask: unknown = entry.mask;
    // 모르는 종류로 가린 토막도 가린 것으로 보이게, 종류를 모르면 전체를 받지 않습니다.
    if (mask !== null && !isMaskKind(mask)) {
      return null;
    }
    segments.push({ text: entry.text, mask });
  }
  return segments;
}

/**
 * 미리 보기의 표본 하나를 읽습니다.
 * @param {unknown} data - 표본의 JSON
 * @returns {PreviewItem | null} 읽은 표본. 모양이 다르면 null
 */
function parsePreviewItem(data: unknown): PreviewItem | null {
  if (!isRecord(data)) {
    return null;
  }
  const sampleId: unknown = data.sample_id;
  const maskCount: unknown = data.mask_count;
  const question = parseSegments(data.question);
  const answer = parseSegments(data.answer);
  if (typeof sampleId !== "string" || typeof maskCount !== "number") {
    return null;
  }
  if (question === null || answer === null) {
    return null;
  }
  return { sampleId, question, answer, maskCount };
}

/**
 * 종류마다의 수를 읽습니다. 빠진 종류는 0으로 봅니다.
 * @param {unknown} data - 수의 JSON
 * @returns {Record<MaskKind, number> | null} 읽은 수. 모양이 다르면 null
 */
function parseMaskCounts(data: unknown): Record<MaskKind, number> | null {
  if (!isRecord(data)) {
    return null;
  }
  const counts: Record<MaskKind, number> = {
    phone: 0,
    address: 0,
    secret: 0,
    email: 0,
    account: 0,
    phrase: 0,
  };
  for (const kind of MASK_KINDS) {
    const value: unknown = data[kind];
    if (value === undefined) {
      continue;
    }
    if (typeof value !== "number") {
      return null;
    }
    counts[kind] = value;
  }
  return counts;
}

/**
 * 내보내기 전의 미리 보기를 읽습니다.
 * @param {unknown} data - 미리 보기의 JSON
 * @returns {ExportPreview | null} 읽은 미리 보기. 모양이 다르면 null
 */
export function parseExportPreview(data: unknown): ExportPreview | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const sampleCount: unknown = data.sample_count;
  const scannedCount: unknown = data.scanned_count;
  const flaggedCount: unknown = data.flagged_count;
  const maskTotal: unknown = data.mask_total;
  const maskCounts = parseMaskCounts(data.mask_counts);

  if (typeof sampleCount !== "number" || typeof scannedCount !== "number") {
    return null;
  }
  if (typeof flaggedCount !== "number" || typeof maskTotal !== "number") {
    return null;
  }
  if (maskCounts === null) {
    return null;
  }
  const items: PreviewItem[] = [];
  for (const entry of data.items) {
    const item = parsePreviewItem(entry);
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return { sampleCount, scannedCount, flaggedCount, maskTotal, maskCounts, items };
}

/**
 * 가릴 문구의 목록을 읽습니다.
 * @param {unknown} data - 문구 목록의 JSON
 * @returns {string[] | null} 읽은 문구들. 모양이 다르면 null
 */
export function parseMaskedPhrases(data: unknown): string[] | null {
  if (!isRecord(data) || !Array.isArray(data.phrases)) {
    return null;
  }
  const phrases: string[] = [];
  for (const entry of data.phrases) {
    if (typeof entry !== "string") {
      return null;
    }
    phrases.push(entry);
  }
  return phrases;
}

/**
 * 피드백 설정에서 민감한 도구의 결과를 빼는 중인지를 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {boolean | null} 빼는 중인지. 모양이 다르면 null
 */
export function parseSensitiveExclusion(data: unknown): boolean | null {
  if (!isRecord(data) || typeof data.exclude_sensitive_tools !== "boolean") {
    return null;
  }
  return data.exclude_sensitive_tools;
}

/**
 * 모은 기록을 지운 결과를 읽습니다.
 * @param {unknown} data - 지운 수의 JSON
 * @returns {ClearedRecords | null} 지운 수. 모양이 다르면 null
 */
export function parseClearedRecords(data: unknown): ClearedRecords | null {
  if (!isRecord(data)) {
    return null;
  }
  const { samples, feedback, inputs } = data;
  if (typeof samples !== "number" || typeof feedback !== "number" || typeof inputs !== "number") {
    return null;
  }
  return { samples, feedback, inputs };
}
