/**
 * @file quietHours.ts
 * @description 조용한 시간 설정을 읽고, 바꾸는 요청의 내용을 만듭니다.
 * @module features/settings/lib/quietHours
 */

import {
  QUIET_RINGS,
  type QuietHours,
  type QuietHoursPatch,
  type QuietRings,
} from "@/features/settings/types/quietHours";

/** 시와 분(HH:MM). */
const CLOCK_TEXT = /^([01]\d|2[0-3]):[0-5]\d$/;
/** 백엔드가 주는 시각(HH:MM:SS). 초 아래는 있을 수도 있습니다. */
const BACKEND_TIME = /^(([01]\d|2[0-3]):[0-5]\d)(:[0-5]\d(\.\d+)?)?$/;

/**
 * 글이 시와 분(HH:MM)인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 00:00부터 23:59 사이의 시각이면 true
 */
export function isClockText(value: unknown): value is string {
  return typeof value === "string" && CLOCK_TEXT.test(value);
}

/**
 * 값이 조용한 시간에 소리를 내는 것의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
export function isQuietRings(value: unknown): value is QuietRings {
  return QUIET_RINGS.some((rings) => rings === value);
}

/**
 * 백엔드가 준 시각에서 시와 분만 읽습니다.
 * @param {unknown} value - 시각의 글(HH:MM:SS)
 * @returns {string | null} HH:MM. 시각이 아니면 null
 */
function readClock(value: unknown): string | null {
  if (typeof value !== "string") {
    return null;
  }
  const match = BACKEND_TIME.exec(value);
  return match === null ? null : match[1];
}

/**
 * 백엔드가 준 조용한 시간 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {QuietHours | null} 읽은 설정. 모양이 다르면 null
 */
export function parseQuietHours(data: unknown): QuietHours | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const start = readClock(record.start);
  const end = readClock(record.end);
  const { rings } = record;

  if (typeof record.is_enabled !== "boolean" || typeof record.is_quiet_now !== "boolean") {
    return null;
  }
  if (start === null || end === null || !isQuietRings(rings)) {
    return null;
  }
  return {
    isEnabled: record.is_enabled,
    start,
    end,
    rings,
    isQuietNow: record.is_quiet_now,
  };
}

/**
 * 바꿀 항목을 백엔드가 받는 이름으로 옮깁니다.
 * @param {QuietHoursPatch} patch - 바꿀 항목
 * @returns {Record<string, unknown>} 요청의 내용
 */
export function toQuietHoursBody(patch: QuietHoursPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.isEnabled !== undefined) {
    body.is_enabled = patch.isEnabled;
  }
  if (patch.start !== undefined) {
    body.start = patch.start;
  }
  if (patch.end !== undefined) {
    body.end = patch.end;
  }
  if (patch.rings !== undefined) {
    body.rings = patch.rings;
  }
  return body;
}

/**
 * 한 항목의 값이 받을 수 있는 모양인지 확인합니다.
 * @param {string} name - 항목의 이름
 * @param {unknown} value - 항목의 값
 * @returns {boolean} 아는 항목이고 모양이 맞으면 true
 */
function isPatchItemValid(name: string, value: unknown): boolean {
  if (name === "is_enabled") {
    return typeof value === "boolean";
  }
  if (name === "start" || name === "end") {
    return isClockText(value);
  }
  if (name === "rings") {
    return isQuietRings(value);
  }
  return false;
}

/**
 * 조용한 시간을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 모양이 다른 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizeQuietHoursPatch(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const entries = Object.entries(body);
  if (entries.length === 0) {
    return null;
  }
  const isValid = entries.every(([name, value]) => isPatchItemValid(name, value));
  return isValid ? Object.fromEntries(entries) : null;
}
