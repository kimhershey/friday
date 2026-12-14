/**
 * @file settingsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 화면 설정 API를 부릅니다.
 * @module features/settings/services/settingsClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import {
  parseUiSettings,
  toUiSettingsBody,
  type UiSettings,
  type UiSettingsPatch,
} from "@/common/theme/uiSettings";
import type { ApiResult } from "@/common/types/api";

const UI_SETTINGS_API_PATH = "/api/settings/ui";

/**
 * 화면 설정에서 적은 항목만 바꿉니다.
 * @param {UiSettingsPatch} patch - 바꿀 항목(테마, 표시 언어, 움직임 줄이기, 막의 투명도)
 * @returns {Promise<ApiResult<UiSettings>>} 바뀐 화면 설정
 */
export async function requestSaveUiSettings(
  patch: UiSettingsPatch,
): Promise<ApiResult<UiSettings>> {
  const result = await requestJson(UI_SETTINGS_API_PATH, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(toUiSettingsBody(patch)),
  });
  return parseResult(result, parseUiSettings);
}
