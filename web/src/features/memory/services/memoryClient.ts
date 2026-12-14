/**
 * @file memoryClient.ts
 * @description 브라우저가 웹 서버(BFF)의 기억 API를 부릅니다.
 * @module features/memory/services/memoryClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseMemoryBoard, parseMemorySettings } from "@/features/memory/lib/memoryParse";
import type {
  MemoryBoard,
  MemorySettingKey,
  MemorySettings,
} from "@/features/memory/types/memory";

const MEMORIES_API_PATH = "/api/memories";
const SETTINGS_API_PATH = `${MEMORIES_API_PATH}/settings`;

/** 최대 건수의 API 항목 이름. */
const MAX_COUNT_FIELD = "max_count";

/** 화면의 설정 이름과 API의 항목 이름. */
const SETTING_FIELDS: Readonly<Record<MemorySettingKey, string>> = {
  autoSave: "auto_save",
  autoUse: "auto_use",
};

/**
 * 기억 한 건의 API 경로를 만듭니다.
 * @param {string} memoryId - 기억 번호
 * @returns {string} API 경로
 */
function memoryPath(memoryId: string): string {
  return `${MEMORIES_API_PATH}/${encodeURIComponent(memoryId)}`;
}

/**
 * 기억을 새로 넣은 것부터 모두 가져옵니다.
 * @returns {Promise<ApiResult<MemoryBoard>>} 기억 목록과 건수
 */
export async function requestMemories(): Promise<ApiResult<MemoryBoard>> {
  return parseResult(await requestJson(MEMORIES_API_PATH), parseMemoryBoard);
}

/**
 * 직접 적은 기억을 넣습니다.
 * @param {string} text - 기억의 글
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMemoryAdd(text: string): Promise<ApiResult<null>> {
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ text }) };
  return discardValue(await requestJson(MEMORIES_API_PATH, init));
}

/**
 * 기억의 글을 고칩니다.
 * @param {string} memoryId - 기억 번호
 * @param {string} text - 고친 글
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMemoryEdit(memoryId: string, text: string): Promise<ApiResult<null>> {
  const init = { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ text }) };
  return discardValue(await requestJson(memoryPath(memoryId), init));
}

/**
 * 확인을 기다리던 기억을 대답에 쓰기로 합니다.
 * @param {string} memoryId - 기억 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMemoryConfirm(memoryId: string): Promise<ApiResult<null>> {
  const body = JSON.stringify({ trust: "trusted" });
  const init = { method: "PATCH", headers: JSON_HEADERS, body };
  return discardValue(await requestJson(memoryPath(memoryId), init));
}

/**
 * 기억 한 건을 지웁니다.
 * @param {string} memoryId - 기억 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMemoryDelete(memoryId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(memoryPath(memoryId), { method: "DELETE" }));
}

/**
 * 기억 설정을 가져옵니다.
 * @returns {Promise<ApiResult<MemorySettings>>} 기억 설정
 */
export async function requestMemorySettings(): Promise<ApiResult<MemorySettings>> {
  return parseResult(await requestJson(SETTINGS_API_PATH), parseMemorySettings);
}

/**
 * 기억 설정 한 항목을 바꿉니다.
 * @param {MemorySettingKey} key - 바꿀 항목
 * @param {boolean} value - 켬 또는 끔
 * @returns {Promise<ApiResult<MemorySettings>>} 바뀐 기억 설정
 */
export async function requestMemorySettingSave(
  key: MemorySettingKey,
  value: boolean,
): Promise<ApiResult<MemorySettings>> {
  const body = JSON.stringify({ [SETTING_FIELDS[key]]: value });
  const init = { method: "PUT", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(SETTINGS_API_PATH, init), parseMemorySettings);
}

/**
 * 기억 최대 건수를 바꿉니다. 지금 건수보다 낮추면 백엔드가 넘는 기억을 바로 버립니다.
 * @param {number} maxCount - 새 최대 건수
 * @returns {Promise<ApiResult<MemorySettings>>} 바뀐 기억 설정
 */
export async function requestMemoryLimitSave(maxCount: number): Promise<ApiResult<MemorySettings>> {
  const body = JSON.stringify({ [MAX_COUNT_FIELD]: maxCount });
  const init = { method: "PUT", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(SETTINGS_API_PATH, init), parseMemorySettings);
}
