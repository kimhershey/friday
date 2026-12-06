/**
 * @file yieldSettingsServer.ts
 * @description 웹 서버 쪽에서 백엔드의 양보 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/yieldSettingsServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const YIELD_SETTINGS_PATH = "/settings/yield";

/**
 * GPU를 양보하는 규칙을 묻습니다.
 * @returns {Promise<BackendResult>} 양보하는 방식과 양보할 프로그램
 */
export function fetchYieldSettings(): Promise<BackendResult> {
  return requestBackendJson("GET", YIELD_SETTINGS_PATH);
}

/**
 * 양보하는 규칙에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 규칙
 */
export function saveYieldSettings(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", YIELD_SETTINGS_PATH, { body: patch });
}

/**
 * 양보할 프로그램으로 고를 만한, 지금 켜져 있는 프로그램을 묻습니다.
 * @returns {Promise<BackendResult>} 실행 파일의 이름들
 */
export function fetchYieldCandidates(): Promise<BackendResult> {
  return requestBackendJson("GET", `${YIELD_SETTINGS_PATH}/candidates`);
}
