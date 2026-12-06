/**
 * @file displayOptionsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 표시 창 설정 API를 부릅니다.
 * @module features/settings/services/displayOptionsClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseDisplayOptions, toDisplayOptionsBody } from "@/features/settings/lib/displayOptions";
import type { DisplayOptions, DisplayOptionsPatch } from "@/features/settings/types/displayOptions";

const DISPLAY_OPTIONS_API_PATH = "/api/settings/display";

/**
 * 전체 화면 프로그램 위에 띄울지, 화면 캡처에 넣을지, 마크를 띄울 모니터를 가져옵니다.
 * @returns {Promise<ApiResult<DisplayOptions>>} 표시 창의 설정 또는 오류 코드
 */
export async function requestDisplayOptions(): Promise<ApiResult<DisplayOptions>> {
  return parseResult(await requestJson(DISPLAY_OPTIONS_API_PATH), parseDisplayOptions);
}

/**
 * 표시 창의 설정에서 적은 항목만 바꿉니다.
 * @param {DisplayOptionsPatch} patch - 바꿀 항목
 * @returns {Promise<ApiResult<DisplayOptions>>} 바뀐 설정 또는 오류 코드
 */
export async function requestSaveDisplayOptions(
  patch: DisplayOptionsPatch,
): Promise<ApiResult<DisplayOptions>> {
  const init = {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(toDisplayOptionsBody(patch)),
  };
  return parseResult(await requestJson(DISPLAY_OPTIONS_API_PATH, init), parseDisplayOptions);
}
