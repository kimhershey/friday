/**
 * @file listeningServer.ts
 * @description 웹 서버 쪽에서 백엔드의 듣기 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/listeningServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const LISTENING_PATH = "/settings/listening";

/**
 * 호출어 감도와 이어서 듣는 시간을 묻습니다.
 * @returns {Promise<BackendResult>} 호스트 에이전트가 지금 쓰는 듣기 설정
 */
export function fetchListeningSettings(): Promise<BackendResult> {
  return requestBackendJson("GET", LISTENING_PATH);
}

/**
 * 듣기 설정에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 설정
 */
export function saveListeningSettings(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", LISTENING_PATH, { body: patch });
}
