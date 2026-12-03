/**
 * @file scheduleClient.ts
 * @description 브라우저가 웹 서버(BFF)의 예약 API를 부릅니다.
 * @module features/schedule/services/scheduleClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseScheduleBoard } from "@/features/schedule/lib/scheduleParse";
import type { ScheduleBoard } from "@/features/schedule/types/schedule";

const SCHEDULES_API_PATH = "/api/schedules";

/**
 * 예약 하나의 API 경로를 만듭니다.
 * @param {string} scheduleId - 예약 번호
 * @returns {string} API 경로
 */
function schedulePath(scheduleId: string): string {
  return `${SCHEDULES_API_PATH}/${encodeURIComponent(scheduleId)}`;
}

/**
 * 예약을 먼저 돌아오는 것부터 모두 가져옵니다.
 * @returns {Promise<ApiResult<ScheduleBoard>>} 예약 목록과 다음에 PC를 깨우는 시각
 */
export async function requestSchedules(): Promise<ApiResult<ScheduleBoard>> {
  return parseResult(await requestJson(SCHEDULES_API_PATH), parseScheduleBoard);
}

/**
 * 예약을 만듭니다.
 * @param {Record<string, unknown>} body - 종류, 이름, 때와 그 밖의 값
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestScheduleCreate(
  body: Record<string, unknown>,
): Promise<ApiResult<null>> {
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) };
  return discardValue(await requestJson(SCHEDULES_API_PATH, init));
}

/**
 * 예약을 고칩니다.
 * @param {string} scheduleId - 예약 번호
 * @param {Record<string, unknown>} body - 고칠 항목
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestScheduleUpdate(
  scheduleId: string,
  body: Record<string, unknown>,
): Promise<ApiResult<null>> {
  const init = { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify(body) };
  return discardValue(await requestJson(schedulePath(scheduleId), init));
}

/**
 * 예약 하나를 지웁니다.
 * @param {string} scheduleId - 예약 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestScheduleDelete(scheduleId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(schedulePath(scheduleId), { method: "DELETE" }));
}

/**
 * 명령 예약을 지금 한 번 수행하게 합니다. 결과는 주 화면의 알림 판에 뜹니다.
 * @param {string} scheduleId - 예약 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestScheduleRun(scheduleId: string): Promise<ApiResult<null>> {
  const path = `${schedulePath(scheduleId)}/run`;
  return discardValue(await requestJson(path, { method: "POST" }));
}
