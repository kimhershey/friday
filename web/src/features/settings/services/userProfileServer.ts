/**
 * @file userProfileServer.ts
 * @description 웹 서버 쪽에서 백엔드의 사용자 정보(부르는 이름) API(IF-02)를 부릅니다.
 * @module features/settings/services/userProfileServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const USER_PROFILE_PATH = "/settings/profile";

/**
 * 사용자 정보를 묻습니다.
 * @returns {Promise<BackendResult>} 부르는 이름
 */
export function fetchUserProfile(): Promise<BackendResult> {
  return requestBackendJson("GET", USER_PROFILE_PATH);
}

/**
 * 부르는 이름을 바꿉니다.
 * @param {Record<string, unknown>} body - 걸러 낸 본문
 * @returns {Promise<BackendResult>} 바뀐 사용자 정보
 */
export function saveUserProfile(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", USER_PROFILE_PATH, { body });
}
