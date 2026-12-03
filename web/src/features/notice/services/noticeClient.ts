/**
 * @file noticeClient.ts
 * @description 브라우저가 웹 서버(BFF)의 알림 판 API를 부릅니다.
 * @module features/notice/services/noticeClient
 */

import { JSON_HEADERS, discardValue, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";

const ALARMS_API_PATH = "/api/alarms";

/**
 * 울리는 알람이나 알림 하나를 끕니다. 바뀐 목록은 상태 스트림으로 옵니다.
 * @param {string} runId - 수행 기록의 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestAlarmDismiss(runId: string): Promise<ApiResult<null>> {
  const path = `${ALARMS_API_PATH}/${encodeURIComponent(runId)}/dismiss`;
  return discardValue(await requestJson(path, { method: "POST" }));
}

/**
 * 울리는 알람이나 알림 하나를 조금 뒤로 미룹니다. 바뀐 목록은 상태 스트림으로 옵니다.
 * @param {string} runId - 수행 기록의 번호
 * @param {number} minutes - 미루는 시간(분)
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestAlarmSnooze(runId: string, minutes: number): Promise<ApiResult<null>> {
  const path = `${ALARMS_API_PATH}/${encodeURIComponent(runId)}/snooze`;
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ minutes }) };
  return discardValue(await requestJson(path, init));
}

/**
 * 화면에 띄워 둔 결과 카드 하나를 닫습니다. 바뀐 목록은 상태 스트림으로 옵니다.
 * @param {string} runId - 수행 기록의 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestResultDismiss(runId: string): Promise<ApiResult<null>> {
  const path = `${ALARMS_API_PATH}/results/${encodeURIComponent(runId)}`;
  return discardValue(await requestJson(path, { method: "DELETE" }));
}
