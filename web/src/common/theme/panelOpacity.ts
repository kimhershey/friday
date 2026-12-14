/**
 * @file panelOpacity.ts
 * @description 판의 바탕 진하기(UX-01) — 고르는 값의 범위와, 그것을 읽고 화면에 입힐 값으로 바꾸는 계산입니다.
 * @module common/theme/panelOpacity
 */

import type { ThemeId } from "@/common/theme/themes";

/** 판의 바탕 진하기(퍼센트)로 고를 수 있는 범위. 백엔드(shared/domain/ui.py)와 같습니다. 100이면 뒤가 비치지 않습니다. */
export const PANEL_OPACITY_MIN = 40;
export const PANEL_OPACITY_MAX = 100;

/** 고른 적이 없을 때 테마가 정한 판의 바탕 진하기(퍼센트). 토큰(tokens.css)의 `--frd-panel-alpha`와 같습니다. */
export const DEFAULT_PANEL_OPACITY: Record<ThemeId, number> = { dark: 92, light: 86 };

/** 판의 바탕 진하기를 적어 두는 CSS 변수의 이름. 판을 그리는 CSS(Panel.module.css 등)가 읽습니다. */
export const PANEL_ALPHA_PROPERTY = "--frd-panel-alpha";

/**
 * 값이 고를 수 있는 판의 바탕 진하기인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 범위 안의 정수이면 true
 */
export function isPanelOpacity(value: unknown): value is number {
  if (typeof value !== "number" || !Number.isInteger(value)) {
    return false;
  }
  return value >= PANEL_OPACITY_MIN && value <= PANEL_OPACITY_MAX;
}

/**
 * 백엔드가 준 판의 바탕 진하기를 읽습니다. 고른 적이 없으면 값이 비어 있습니다.
 * @param {unknown} value - 받은 값
 * @returns {{ value: number | null } | null} 읽은 값(고른 적이 없으면 null을 담음). 모양이 다르면 null
 */
export function parsePanelOpacity(value: unknown): { value: number | null } | null {
  if (value === null || value === undefined) {
    return { value: null };
  }
  if (!isPanelOpacity(value)) {
    return null;
  }
  return { value };
}

/**
 * 화면에 보일 판의 바탕 진하기를 고릅니다. 고른 적이 없으면 테마가 정한 값입니다.
 * @param {number | null} chosen - 설정에서 고른 값. 고른 적이 없으면 null
 * @param {ThemeId} theme - 지금 화면에 입힌 테마
 * @returns {number} 진하기(퍼센트)
 */
export function effectivePanelOpacity(chosen: number | null, theme: ThemeId): number {
  return chosen ?? DEFAULT_PANEL_OPACITY[theme];
}

/**
 * 판의 바탕 진하기를 CSS의 alpha로 바꿉니다.
 * @param {number} percent - 진하기(퍼센트)
 * @returns {string} 0.4에서 1 사이의 진하기
 */
export function toPanelAlpha(percent: number): string {
  return (percent / 100).toFixed(2);
}
