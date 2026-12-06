/**
 * @file visualContentClient.ts
 * @description 브라우저가 웹 서버(BFF)의 "눈으로 봐야 할 내용이 생기면" 설정 API를 부릅니다.
 * @module features/settings/services/visualContentClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseVisualContent } from "@/features/settings/lib/visualContent";
import type { VisualContentAction } from "@/features/settings/types/visualContent";

const VISUAL_CONTENT_API_PATH = "/api/settings/visual-content";

/**
 * 눈으로 봐야 할 내용이 생겼을 때 할 일을 가져옵니다.
 * @returns {Promise<ApiResult<VisualContentAction>>} 고른 할 일 또는 오류 코드
 */
export async function requestVisualContent(): Promise<ApiResult<VisualContentAction>> {
  return parseResult(await requestJson(VISUAL_CONTENT_API_PATH), parseVisualContent);
}

/**
 * 눈으로 봐야 할 내용이 생겼을 때 할 일을 바꿉니다.
 * @param {VisualContentAction} action - 고른 할 일
 * @returns {Promise<ApiResult<VisualContentAction>>} 바뀐 할 일 또는 오류 코드
 */
export async function requestSaveVisualContent(
  action: VisualContentAction,
): Promise<ApiResult<VisualContentAction>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ action }) };
  return parseResult(await requestJson(VISUAL_CONTENT_API_PATH, init), parseVisualContent);
}
