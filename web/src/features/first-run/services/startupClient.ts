/**
 * @file startupClient.ts
 * @description 브라우저가 웹 서버(BFF)의 자동 시작 API를 부릅니다.
 * @module features/first-run/services/startupClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseStartupStatus, toStartupBody } from "@/features/first-run/lib/startupParse";
import type { StartupPatch, StartupStatus } from "@/features/first-run/types/startup";

const STARTUP_API_PATH = "/api/startup";

/**
 * 자동 시작의 상태를 가져옵니다.
 * @returns {Promise<ApiResult<StartupStatus>>} 자동 시작의 상태 또는 오류 코드
 */
export async function requestStartup(): Promise<ApiResult<StartupStatus>> {
  return parseResult(await requestJson(STARTUP_API_PATH), parseStartupStatus);
}

/**
 * 적은 설정을 바꿉니다.
 * @param {StartupPatch} patch - 바꿀 설정
 * @returns {Promise<ApiResult<StartupStatus>>} 바꾼 뒤의 상태 또는 오류 코드
 */
export async function requestSaveStartup(patch: StartupPatch): Promise<ApiResult<StartupStatus>> {
  const body = JSON.stringify(toStartupBody(patch));
  const init = { method: "PUT", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(STARTUP_API_PATH, init), parseStartupStatus);
}
