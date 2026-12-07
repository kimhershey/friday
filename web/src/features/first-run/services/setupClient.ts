/**
 * @file setupClient.ts
 * @description 브라우저가 웹 서버(BFF)의 첫 설정 API를 부릅니다.
 * @module features/first-run/services/setupClient
 */

import { parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseSetupStatus } from "@/features/first-run/lib/setupParse";
import type { SetupStatus } from "@/features/first-run/types/setup";

const SETUP_API_PATH = "/api/setup";

/**
 * 첫 설정의 상태를 가져옵니다.
 * @returns {Promise<ApiResult<SetupStatus>>} 첫 설정의 상태 또는 오류 코드
 */
export async function requestSetup(): Promise<ApiResult<SetupStatus>> {
  return parseResult(await requestJson(SETUP_API_PATH), parseSetupStatus);
}

/**
 * 첫 설정을 마쳤다고 알립니다.
 * @returns {Promise<ApiResult<SetupStatus>>} 마친 뒤의 상태 또는 오류 코드
 */
export async function requestCompleteSetup(): Promise<ApiResult<SetupStatus>> {
  const init = { method: "POST" };
  return parseResult(await requestJson(`${SETUP_API_PATH}/complete`, init), parseSetupStatus);
}
