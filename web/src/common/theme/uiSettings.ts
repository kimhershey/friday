/**
 * @file uiSettings.ts
 * @description 화면 설정(테마, 표시 언어, 움직임 줄이기, 막의 투명도, 판의 바탕 진하기)의 모양과 그것을 읽는 함수입니다. 서버, 제공자, 설정 창이 함께 씁니다.
 * @module common/theme/uiSettings
 */

import { isMotionChoice, type MotionChoice } from "@/common/theme/motion";
import { isPanelOpacity, parsePanelOpacity } from "@/common/theme/panelOpacity";
import { isThemeChoice, type ThemeChoice } from "@/common/theme/themes";
import { parseVeil, sanitizeVeilPatch, type VeilTransparency } from "@/common/theme/veil";
import { isLocaleId, type LocaleId } from "@/i18n/config";

/** 상태 스트림에서 화면 설정이 바뀐 것을 알리는 사건의 이름. 백엔드의 이름과 같아야 합니다. */
export const UI_SETTINGS_EVENT = "ui_settings";

export type UiSettings = {
  /** 설정에서 고른 테마 */
  theme: ThemeChoice;
  /** 표시 언어 */
  locale: LocaleId;
  /** 움직임 줄이기 */
  motion: MotionChoice;
  /** 화면 모드마다의 막의 투명도(퍼센트) */
  veil: VeilTransparency;
  /** 판의 바탕 진하기(퍼센트). 고른 적이 없으면 null이고 테마의 값을 따릅니다. */
  panelOpacity: number | null;
};

/** 판의 바탕 진하기를 주고받을 때의 항목 이름. 백엔드(backend/app/schemas/ui_settings.py)와 같습니다. */
const PANEL_OPACITY_FIELD = "panel_opacity";

/** 화면 설정에서 바꿀 항목. 막의 투명도는 바꿀 모드만 적습니다. 판의 바탕 진하기는 고른 값만 적습니다. */
export type UiSettingsPatch = Partial<Omit<UiSettings, "veil" | "panelOpacity">> & {
  veil?: Partial<VeilTransparency>;
  panelOpacity?: number;
};

/**
 * 백엔드가 준 화면 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {UiSettings | null} 읽은 설정. 모양이 다르면 null
 */
export function parseUiSettings(data: unknown): UiSettings | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const { theme, locale, motion } = data as Record<string, unknown>;
  if (!isThemeChoice(theme) || !isLocaleId(locale) || !isMotionChoice(motion)) {
    return null;
  }
  const veil = parseVeil((data as Record<string, unknown>).veil);
  const panelOpacity = parsePanelOpacity((data as Record<string, unknown>)[PANEL_OPACITY_FIELD]);
  if (veil === null || panelOpacity === null) {
    return null;
  }
  return { theme, locale, motion, veil, panelOpacity: panelOpacity.value };
}

/**
 * 화면 설정을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {UiSettingsPatch | null} 바꿀 항목. 올바르지 않거나 비었으면 null
 */
export function sanitizeUiSettingsPatch(body: Record<string, unknown>): UiSettingsPatch | null {
  const patch: UiSettingsPatch = {};
  for (const [name, value] of Object.entries(body)) {
    if (name === "theme" && isThemeChoice(value)) {
      patch.theme = value;
      continue;
    }
    if (name === "locale" && isLocaleId(value)) {
      patch.locale = value;
      continue;
    }
    if (name === "motion" && isMotionChoice(value)) {
      patch.motion = value;
      continue;
    }
    if (name === PANEL_OPACITY_FIELD && isPanelOpacity(value)) {
      patch.panelOpacity = value;
      continue;
    }
    const veil = name === "veil" ? sanitizeVeilPatch(value) : null;
    if (veil !== null) {
      patch.veil = veil;
      continue;
    }
    return null;
  }
  return Object.keys(patch).length === 0 ? null : patch;
}

/**
 * 바꿀 항목을 백엔드에 보낼 모양으로 바꿉니다. 브라우저와 웹 서버가 같은 모양을 씁니다.
 * @param {UiSettingsPatch} patch - 바꿀 항목
 * @returns {Record<string, unknown>} 요청의 본문
 */
export function toUiSettingsBody(patch: UiSettingsPatch): Record<string, unknown> {
  const { panelOpacity, ...rest } = patch;
  if (panelOpacity === undefined) {
    return rest;
  }
  return { ...rest, [PANEL_OPACITY_FIELD]: panelOpacity };
}
