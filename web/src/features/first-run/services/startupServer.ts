/**
 * @file startupServer.ts
 * @description 웹 서버 쪽에서 백엔드의 자동 시작 API(IF-02)를 부릅니다.
 * @module features/first-run/services/startupServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const STARTUP_PATH = "/startup";

/**
 * 자동 시작의 상태를 묻습니다.
 * @returns {Promise<BackendResult>} 자동 시작, 깨우기 타이머, 자동 로그인의 상태와 시작할 때의 모드
 */
export function fetchStartup(): Promise<BackendResult> {
  return requestBackendJson("GET", STARTUP_PATH);
}

/**
 * 적은 설정을 바꿔 달라고 합니다.
 * @param {Record<string, unknown>} body - 걸러 낸 바꿀 설정
 * @returns {Promise<BackendResult>} 바꾼 뒤의 상태
 */
export function saveStartup(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", STARTUP_PATH, { body });
}
