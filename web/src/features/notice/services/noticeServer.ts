/**
 * @file noticeServer.ts
 * @description 웹 서버 쪽에서 백엔드의 알림 판 API(IF-02)를 부릅니다.
 * @module features/notice/services/noticeServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const ALARMS_PATH = "/alarms";

/**
 * 울리는 알람이나 알림 하나를 끕니다. 지금 울리는지는 백엔드가 다시 확인합니다.
 * @param {string} runId - 확인된 수행 기록의 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function dismissAlarm(runId: string): Promise<BackendResult> {
  return requestBackendJson("POST", `${ALARMS_PATH}/${runId}/dismiss`);
}

/**
 * 울리는 알람이나 알림 하나를 조금 뒤로 미룹니다.
 * @param {string} runId - 확인된 수행 기록의 번호
 * @param {Record<string, unknown>} body - 미루는 시간(분)
 * @returns {Promise<BackendResult>} 실제로 미룬 시간
 */
export function snoozeAlarm(runId: string, body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("POST", `${ALARMS_PATH}/${runId}/snooze`, { body });
}

/**
 * 화면에 띄워 둔 결과 카드 하나를 닫습니다.
 * @param {string} runId - 확인된 수행 기록의 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function dismissResult(runId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${ALARMS_PATH}/results/${runId}`);
}
