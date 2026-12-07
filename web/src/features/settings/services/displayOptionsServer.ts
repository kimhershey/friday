/**
 * @file displayOptionsServer.ts
 * @description 웹 서버 쪽에서 백엔드의 표시 창 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/displayOptionsServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const DISPLAY_OPTIONS_PATH = "/settings/display";

/**
 * 전체 화면 프로그램 위에 띄울지, 화면 캡처에 넣을지, 마크를 띄울 모니터를 묻습니다.
 * @returns {Promise<BackendResult>} 호스트 에이전트가 지금 쓰는 표시 창의 설정
 */
export function fetchDisplayOptions(): Promise<BackendResult> {
  return requestBackendJson("GET", DISPLAY_OPTIONS_PATH);
}

/**
 * 표시 창의 설정에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 설정
 */
export function saveDisplayOptions(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", DISPLAY_OPTIONS_PATH, { body: patch });
}
