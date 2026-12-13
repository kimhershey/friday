/**
 * @file browserWindowServer.ts
 * @description 웹 서버 쪽에서 백엔드에 프라이데이의 Chrome 창을 띄워 달라고 합니다(IF-02, WB-06).
 * @module features/settings/services/browserWindowServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const BROWSER_WINDOW_PATH = "/browser/window";

/**
 * 프라이데이가 조작하는 Chrome 창을 띄워 맨 앞으로 가져오게 합니다.
 * @returns {Promise<BackendResult>} 띄웠으면 내용 없는 답
 */
export function showBrowserWindow(): Promise<BackendResult> {
  return requestBackendJson("POST", BROWSER_WINDOW_PATH);
}
