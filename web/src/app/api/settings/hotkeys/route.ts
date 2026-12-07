/**
 * @file route.ts
 * @description GET /api/settings/hotkeys — 전역 단축키를 알립니다. PUT — 단축키 하나를 바꿉니다. 설정 창의 단축키 탭이 부릅니다.
 * @module app/api/settings/hotkeys/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeHotkeyChange } from "@/features/settings/lib/hotkeys";
import { fetchHotkeys, saveHotkey } from "@/features/settings/services/hotkeysServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 전역 단축키의 상태를 답합니다.
 * @returns {Promise<Response>} 일마다의 단축키
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchHotkeys(), getServerStrings());
});

/**
 * 단축키 하나를 바꿉니다. 아는 항목만 백엔드로 넘기고, 키 조합은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 상태
 */
export const PUT = withLocalApi(async (request) => {
  const change = sanitizeHotkeyChange(await readJsonObject(request));
  if (change === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveHotkey(change), getServerStrings());
});
