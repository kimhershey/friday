/**
 * @file quietHoursClient.ts
 * @description 브라우저가 웹 서버(BFF)의 조용한 시간 설정 API를 부릅니다.
 * @module features/settings/services/quietHoursClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseQuietHours, toQuietHoursBody } from "@/features/settings/lib/quietHours";
import type { QuietHours, QuietHoursPatch } from "@/features/settings/types/quietHours";

const QUIET_HOURS_API_PATH = "/api/settings/quiet-hours";

/**
 * 조용한 시간 설정을 가져옵니다.
 * @returns {Promise<ApiResult<QuietHours>>} 조용한 시간 설정 또는 오류 코드
 */
export async function requestQuietHours(): Promise<ApiResult<QuietHours>> {
  return parseResult(await requestJson(QUIET_HOURS_API_PATH), parseQuietHours);
}

/**
 * 조용한 시간 설정에서 적은 항목만 바꿉니다.
 * @param {QuietHoursPatch} patch - 바꿀 항목
 * @returns {Promise<ApiResult<QuietHours>>} 바뀐 설정 또는 오류 코드
 */
export async function requestSaveQuietHours(
  patch: QuietHoursPatch,
): Promise<ApiResult<QuietHours>> {
  const body = JSON.stringify(toQuietHoursBody(patch));
  const init = { method: "PUT", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(QUIET_HOURS_API_PATH, init), parseQuietHours);
}
