/**
 * @file userProfileClient.ts
 * @description 브라우저가 웹 서버(BFF)의 사용자 정보(부르는 이름) API를 부릅니다.
 * @module features/settings/services/userProfileClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseUserProfile } from "@/features/settings/lib/userProfile";
import type { UserProfile } from "@/features/settings/types/userProfile";

const USER_PROFILE_API_PATH = "/api/settings/profile";

/**
 * 사용자 정보를 가져옵니다.
 * @returns {Promise<ApiResult<UserProfile>>} 부르는 이름 또는 오류 코드
 */
export async function requestUserProfile(): Promise<ApiResult<UserProfile>> {
  return parseResult(await requestJson(USER_PROFILE_API_PATH), parseUserProfile);
}

/**
 * 부르는 이름을 저장합니다. 빈 글이면 정한 이름을 지웁니다.
 * @param {string} callName - 부르는 이름
 * @returns {Promise<ApiResult<UserProfile>>} 바뀐 사용자 정보 또는 오류 코드
 */
export async function requestSaveCallName(callName: string): Promise<ApiResult<UserProfile>> {
  const body = JSON.stringify({ call_name: callName });
  const init = { method: "PUT", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(USER_PROFILE_API_PATH, init), parseUserProfile);
}
