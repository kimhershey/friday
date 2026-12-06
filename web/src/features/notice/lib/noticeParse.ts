/**
 * @file noticeParse.ts
 * @description 상태 스트림이 준 울리는 알람과 알림의 목록, 결과의 목록, 음성을 만들 수 있는지의 모양을 확인해 읽습니다.
 * @module features/notice/lib/noticeParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  RESULT_KINDS,
  RESULT_STATUSES,
  RINGING_KINDS,
  type ResultItem,
  type RingingItem,
} from "@/features/notice/types/notice";

/**
 * 값이 읽을 수 있는 시각의 글인지 봅니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} ISO 8601 시각이면 true
 */
function isTimeText(value: unknown): value is string {
  return typeof value === "string" && !Number.isNaN(Date.parse(value));
}

/**
 * 울리는 알람이나 알림 하나를 읽습니다.
 * @param {unknown} data - 항목의 JSON
 * @returns {RingingItem | null} 읽은 항목. 모양이 다르면 null
 */
function parseRingingItem(data: unknown): RingingItem | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title, expected_at: expectedAt } = data;
  const kind = RINGING_KINDS.find((item) => item === data.kind);
  if (typeof id !== "string" || typeof title !== "string" || kind === undefined) {
    return null;
  }
  if (!isTimeText(expectedAt)) {
    return null;
  }
  return { id, kind, title, expectedAt };
}

/**
 * 예약을 수행한 결과 하나를 읽습니다.
 * @param {unknown} data - 항목의 JSON
 * @returns {ResultItem | null} 읽은 항목. 모양이 다르면 null
 */
function parseResultItem(data: unknown): ResultItem | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title, summary, finished_at: finishedAt } = data;
  const kind = RESULT_KINDS.find((item) => item === data.kind);
  const status = RESULT_STATUSES.find((item) => item === data.status);
  const hasTexts = typeof id === "string" && typeof title === "string" && typeof summary === "string";
  if (!hasTexts || kind === undefined || status === undefined) {
    return null;
  }
  if (!isTimeText(finishedAt)) {
    return null;
  }
  return { id, kind, title, status, summary, finishedAt };
}

/**
 * 목록의 항목을 모두 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 사건의 내용({ items: [...] })
 * @param {(entry: unknown) => T | null} parseItem - 항목 하나를 읽는 함수
 * @returns {T[] | null} 읽은 목록. 모양이 다르면 null
 */
function parseItems<T>(data: unknown, parseItem: (entry: unknown) => T | null): T[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const items: T[] = [];
  for (const entry of data.items) {
    const item = parseItem(entry);
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return items;
}

/**
 * 지금 울리는 알람과 알림의 목록을 읽습니다.
 * @param {unknown} data - 상태 스트림의 alarms 사건 내용
 * @returns {RingingItem[] | null} 먼저 울리기 시작한 것부터. 모양이 다르면 null
 */
export function parseRinging(data: unknown): RingingItem[] | null {
  return parseItems(data, parseRingingItem);
}

/**
 * 닫지 않은 결과의 목록을 읽습니다.
 * @param {unknown} data - 상태 스트림의 schedule_results 사건 내용
 * @returns {ResultItem[] | null} 새로 끝난 것부터. 모양이 다르면 null
 */
export function parseResults(data: unknown): ResultItem[] | null {
  return parseItems(data, parseResultItem);
}

/**
 * 음성을 만들지 못하고 있는지를 읽습니다(VR-18).
 * @param {unknown} data - 상태 스트림의 speech_output 사건 내용
 * @returns {boolean | null} 만들지 못하고 있으면 true. 모양이 다르면 null
 */
export function parseSpeechOutput(data: unknown): boolean | null {
  if (!isRecord(data) || typeof data.is_failing !== "boolean") {
    return null;
  }
  return data.is_failing;
}
