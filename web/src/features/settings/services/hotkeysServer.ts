/**
 * @file hotkeysServer.ts
 * @description 웹 서버 쪽에서 백엔드의 전역 단축키 API(IF-02)를 부릅니다.
 * @module features/settings/services/hotkeysServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { HotkeyChange } from "@/features/settings/types/hotkeys";

const HOTKEYS_PATH = "/settings/hotkeys";

/**
 * 전역 단축키의 상태를 묻습니다.
 * @returns {Promise<BackendResult>} 일마다의 단축키와 등록 여부
 */
export function fetchHotkeys(): Promise<BackendResult> {
  return requestBackendJson("GET", HOTKEYS_PATH);
}

/**
 * 단축키 하나를 바꿔 달라고 합니다.
 * @param {HotkeyChange} change - 걸러 낸 바꿀 단축키
 * @returns {Promise<BackendResult>} 바꾼 뒤의 상태
 */
export function saveHotkey(change: HotkeyChange): Promise<BackendResult> {
  return requestBackendJson("PUT", HOTKEYS_PATH, { body: change });
}
