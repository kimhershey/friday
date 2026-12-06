/**
 * @file yieldSettingsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 양보 설정 API를 부릅니다.
 * @module features/settings/services/yieldSettingsClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseYieldCandidates, parseYieldSettings } from "@/features/settings/lib/yieldSettings";
import type { YieldMethod, YieldSettings } from "@/features/settings/types/yieldSettings";

const YIELD_SETTINGS_API_PATH = "/api/settings/yield";

/**
 * GPU를 양보하는 규칙을 가져옵니다.
 * @returns {Promise<ApiResult<YieldSettings>>} 규칙 또는 오류 코드
 */
export async function requestYieldSettings(): Promise<ApiResult<YieldSettings>> {
  return parseResult(await requestJson(YIELD_SETTINGS_API_PATH), parseYieldSettings);
}

/**
 * 양보할 프로그램으로 고를 만한, 지금 켜져 있는 프로그램을 가져옵니다.
 * @returns {Promise<ApiResult<string[]>>} 실행 파일의 이름들 또는 오류 코드
 */
export async function requestYieldCandidates(): Promise<ApiResult<string[]>> {
  const result = await requestJson(`${YIELD_SETTINGS_API_PATH}/candidates`);
  return parseResult(result, parseYieldCandidates);
}

/**
 * 양보하는 방식을 바꿉니다.
 * @param {YieldMethod} method - 고른 방식
 * @returns {Promise<ApiResult<YieldSettings>>} 바뀐 규칙 또는 오류 코드
 */
export function requestSaveYieldMethod(method: YieldMethod): Promise<ApiResult<YieldSettings>> {
  return save({ method });
}

/**
 * 양보할 프로그램의 목록을 바꿉니다.
 * @param {string[]} programs - 바꾼 뒤의 전체 목록
 * @returns {Promise<ApiResult<YieldSettings>>} 바뀐 규칙 또는 오류 코드
 */
export function requestSaveYieldPrograms(programs: string[]): Promise<ApiResult<YieldSettings>> {
  return save({ programs });
}

/**
 * 바꿀 항목을 보내고 바뀐 규칙을 읽습니다.
 * @param {Record<string, unknown>} patch - 바꿀 항목
 * @returns {Promise<ApiResult<YieldSettings>>} 바뀐 규칙 또는 오류 코드
 */
async function save(patch: Record<string, unknown>): Promise<ApiResult<YieldSettings>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(patch) };
  const result = await requestJson(YIELD_SETTINGS_API_PATH, init);
  return parseResult(result, parseYieldSettings);
}
