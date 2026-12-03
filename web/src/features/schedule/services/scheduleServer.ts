/**
 * @file scheduleServer.ts
 * @description 웹 서버 쪽에서 백엔드의 예약 API(IF-02)를 부릅니다.
 * @module features/schedule/services/scheduleServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const SCHEDULES_PATH = "/schedules";

/**
 * 예약을 먼저 돌아오는 것부터 모두 묻습니다.
 * @returns {Promise<BackendResult>} 예약 목록과 다음에 PC를 깨우는 시각
 */
export function fetchSchedules(): Promise<BackendResult> {
  return requestBackendJson("GET", SCHEDULES_PATH);
}

/**
 * 예약을 만듭니다. 값이 종류와 맞는지는 백엔드가 확인합니다.
 * @param {Record<string, unknown>} body - 종류, 이름, 때와 그 밖의 값
 * @returns {Promise<BackendResult>} 만든 예약
 */
export function createSchedule(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("POST", SCHEDULES_PATH, { body });
}

/**
 * 예약에서 적은 항목만 고칩니다.
 * @param {string} scheduleId - 확인된 예약 번호
 * @param {Record<string, unknown>} body - 고칠 항목
 * @returns {Promise<BackendResult>} 바뀐 예약
 */
export function updateSchedule(
  scheduleId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PATCH", `${SCHEDULES_PATH}/${scheduleId}`, { body });
}

/**
 * 예약 하나를 지웁니다.
 * @param {string} scheduleId - 확인된 예약 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function deleteSchedule(scheduleId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${SCHEDULES_PATH}/${scheduleId}`);
}

/**
 * 명령 예약을 지금 한 번 수행하게 합니다. 수행은 기다리지 않습니다.
 * @param {string} scheduleId - 확인된 예약 번호
 * @returns {Promise<BackendResult>} 넣은 수행 기록의 번호
 */
export function runScheduleNow(scheduleId: string): Promise<BackendResult> {
  return requestBackendJson("POST", `${SCHEDULES_PATH}/${scheduleId}/run`);
}
