/**
 * @file permissionSettingsServer.ts
 * @description 웹 서버 쪽에서 백엔드의 권한 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/permissionSettingsServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const PERMISSION_SETTINGS_PATH = "/settings/permissions";

/**
 * 권한 설정을 묻습니다.
 * @returns {Promise<BackendResult>} 승인의 대답을 기다리는 시간과 열어도 되는 내부 주소
 */
export function fetchPermissionSettings(): Promise<BackendResult> {
  return requestBackendJson("GET", PERMISSION_SETTINGS_PATH);
}

/**
 * 권한 설정에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 권한 설정
 */
export function savePermissionSettings(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", PERMISSION_SETTINGS_PATH, { body: patch });
}
