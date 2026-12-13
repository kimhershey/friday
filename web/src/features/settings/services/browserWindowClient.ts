/**
 * @file browserWindowClient.ts
 * @description 브라우저가 웹 서버(BFF)에 프라이데이의 Chrome 창을 띄워 달라고 합니다(WB-06).
 * @module features/settings/services/browserWindowClient
 */

import { requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";

const BROWSER_WINDOW_API_PATH = "/api/browser/window";

/**
 * 프라이데이가 조작하는 Chrome 창을 띄워 달라고 합니다.
 * @returns {Promise<ApiResult<unknown>>} 띄웠으면 성공, 아니면 오류 코드
 */
export function requestShowBrowserWindow(): Promise<ApiResult<unknown>> {
  return requestJson(BROWSER_WINDOW_API_PATH, { method: "POST" });
}
