/**
 * @file uiSettings.ts
 * @description 웹 서버가 백엔드에서 화면 설정(테마, 표시 언어)을 읽고 바꿉니다.
 * @module common/server/uiSettings
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import { DEFAULT_MOTION_CHOICE } from "@/common/theme/motion";
import { DEFAULT_THEME_CHOICE } from "@/common/theme/themes";
import {
  parseUiSettings,
  toUiSettingsBody,
  type UiSettings,
  type UiSettingsPatch,
} from "@/common/theme/uiSettings";
import { DEFAULT_VEIL } from "@/common/theme/veil";
import type { BackendResult } from "@/common/types/backend";
import { getServerLocale } from "@/i18n/server";

const UI_SETTINGS_PATH = "/settings/ui";
/** 화면을 처음 그릴 때 설정을 기다리는 시간(ms). 백엔드가 늦으면 기본값으로 그립니다. */
const FIRST_PAINT_TIMEOUT_MS = 1500;

/**
 * 화면 설정을 묻습니다.
 * @returns {Promise<BackendResult>} 화면 설정
 */
export function fetchUiSettings(): Promise<BackendResult> {
  return requestBackendJson("GET", UI_SETTINGS_PATH);
}

/**
 * 화면 설정에서 적은 항목만 바꿉니다.
 * @param {UiSettingsPatch} patch - 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 화면 설정
 */
export function saveUiSettings(patch: UiSettingsPatch): Promise<BackendResult> {
  return requestBackendJson("PUT", UI_SETTINGS_PATH, { body: toUiSettingsBody(patch) });
}

/**
 * 화면을 처음 그릴 때 쓸 설정을 읽습니다. 백엔드에 닿지 못하면 기본 테마와 서버 설정의 언어를 씁니다.
 * @returns {Promise<UiSettings>} 처음 그릴 때의 테마와 표시 언어
 */
export async function readInitialUiSettings(): Promise<UiSettings> {
  const fallback: UiSettings = {
    theme: DEFAULT_THEME_CHOICE,
    locale: getServerLocale(),
    motion: DEFAULT_MOTION_CHOICE,
    veil: DEFAULT_VEIL,
    panelOpacity: null,
  };
  try {
    const result = await requestBackendJson("GET", UI_SETTINGS_PATH, {
      timeoutMs: FIRST_PAINT_TIMEOUT_MS,
    });
    if (result.kind !== "ok") {
      return fallback;
    }
    return parseUiSettings(result.data) ?? fallback;
  } catch {
    // 연결 설정이 틀렸을 때: 화면은 기본값으로 그리고, 오류는 상태 판이 알립니다.
    return fallback;
  }
}
