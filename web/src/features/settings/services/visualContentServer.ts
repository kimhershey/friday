/**
 * @file visualContentServer.ts
 * @description 웹 서버 쪽에서 백엔드의 "눈으로 봐야 할 내용이 생기면" 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/visualContentServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { VisualContentAction } from "@/features/settings/types/visualContent";

const VISUAL_CONTENT_PATH = "/display/visual-content";

/**
 * 눈으로 봐야 할 내용이 생겼을 때 할 일을 묻습니다.
 * @returns {Promise<BackendResult>} 고른 할 일
 */
export function fetchVisualContent(): Promise<BackendResult> {
  return requestBackendJson("GET", VISUAL_CONTENT_PATH);
}

/**
 * 눈으로 봐야 할 내용이 생겼을 때 할 일을 바꿉니다.
 * @param {VisualContentAction} action - 확인된 할 일
 * @returns {Promise<BackendResult>} 바뀐 할 일
 */
export function saveVisualContent(action: VisualContentAction): Promise<BackendResult> {
  return requestBackendJson("PUT", VISUAL_CONTENT_PATH, { body: { action } });
}
