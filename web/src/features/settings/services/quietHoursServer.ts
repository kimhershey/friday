/**
 * @file quietHoursServer.ts
 * @description 웹 서버 쪽에서 백엔드의 조용한 시간 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/quietHoursServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const QUIET_HOURS_PATH = "/settings/quiet-hours";

/**
 * 조용한 시간 설정을 묻습니다.
 * @returns {Promise<BackendResult>} 쓰는지, 시작과 끝, 소리를 내는 것, 지금이 조용한 시간인지
 */
export function fetchQuietHours(): Promise<BackendResult> {
  return requestBackendJson("GET", QUIET_HOURS_PATH);
}

/**
 * 조용한 시간 설정에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 설정
 */
export function saveQuietHours(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", QUIET_HOURS_PATH, { body: patch });
}
