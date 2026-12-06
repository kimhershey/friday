/**
 * @file listeningClient.ts
 * @description 브라우저가 웹 서버(BFF)의 듣기 설정 API를 부릅니다.
 * @module features/settings/services/listeningClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseListeningSettings, toListeningBody } from "@/features/settings/lib/listening";
import type { ListeningPatch, ListeningSettings } from "@/features/settings/types/listening";

const LISTENING_API_PATH = "/api/settings/listening";

/**
 * 호출어 감도와 이어서 듣는 시간을 가져옵니다.
 * @returns {Promise<ApiResult<ListeningSettings>>} 듣기 설정 또는 오류 코드
 */
export async function requestListeningSettings(): Promise<ApiResult<ListeningSettings>> {
  return parseResult(await requestJson(LISTENING_API_PATH), parseListeningSettings);
}

/**
 * 듣기 설정에서 적은 항목만 바꿉니다.
 * @param {ListeningPatch} patch - 바꿀 항목
 * @returns {Promise<ApiResult<ListeningSettings>>} 바뀐 설정 또는 오류 코드
 */
export async function requestSaveListeningSettings(
  patch: ListeningPatch,
): Promise<ApiResult<ListeningSettings>> {
  const init = {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(toListeningBody(patch)),
  };
  return parseResult(await requestJson(LISTENING_API_PATH, init), parseListeningSettings);
}
