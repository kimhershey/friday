/**
 * @file permissionSettingsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 권한 설정 API를 부릅니다.
 * @module features/settings/services/permissionSettingsClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parsePermissionSettings } from "@/features/settings/lib/permissionSettings";
import type { PermissionSettings } from "@/features/settings/types/permissionSettings";

const PERMISSION_SETTINGS_API_PATH = "/api/settings/permissions";

/**
 * 권한 설정을 가져옵니다.
 * @returns {Promise<ApiResult<PermissionSettings>>} 권한 설정 또는 오류 코드
 */
export async function requestPermissionSettings(): Promise<ApiResult<PermissionSettings>> {
  return parseResult(await requestJson(PERMISSION_SETTINGS_API_PATH), parsePermissionSettings);
}

/**
 * 승인의 대답을 기다리는 시간을 바꿉니다.
 * @param {number} seconds - 고른 시간(초)
 * @returns {Promise<ApiResult<PermissionSettings>>} 바뀐 권한 설정 또는 오류 코드
 */
export function requestSaveApprovalWait(seconds: number): Promise<ApiResult<PermissionSettings>> {
  return save({ approval_wait_seconds: seconds });
}

/**
 * 설정 창에서 더한 내부 주소의 목록을 바꿉니다.
 * @param {string[]} hosts - 바꾼 뒤의 전체 목록
 * @returns {Promise<ApiResult<PermissionSettings>>} 바뀐 권한 설정 또는 오류 코드
 */
export function requestSaveInternalHosts(hosts: string[]): Promise<ApiResult<PermissionSettings>> {
  return save({ internal_hosts: hosts });
}

/**
 * 바꿀 항목을 보내고 바뀐 설정을 읽습니다.
 * @param {Record<string, unknown>} patch - 바꿀 항목
 * @returns {Promise<ApiResult<PermissionSettings>>} 바뀐 권한 설정 또는 오류 코드
 */
async function save(patch: Record<string, unknown>): Promise<ApiResult<PermissionSettings>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(patch) };
  const result = await requestJson(PERMISSION_SETTINGS_API_PATH, init);
  return parseResult(result, parsePermissionSettings);
}
