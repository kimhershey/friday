/**
 * @file veil.ts
 * @description 막의 투명도(UI-12) — 화면 모드마다 고르는 값의 범위와, 그것을 읽고 화면에 입힐 값으로 바꾸는 계산입니다.
 * @module common/theme/veil
 */

/** 막의 투명도(퍼센트)로 고를 수 있는 범위. 백엔드(shared/domain/ui.py)와 같습니다. 100이면 막이 보이지 않습니다. */
export const VEIL_TRANSPARENCY_MIN = 50;
export const VEIL_TRANSPARENCY_MAX = 100;

/** 막을 띄우는 화면 모드. */
export const VEIL_MODES = ["minimized", "maximized"] as const;

export type VeilMode = (typeof VEIL_MODES)[number];

/** 화면 모드마다의 막의 투명도(퍼센트). */
export type VeilTransparency = Record<VeilMode, number>;

/** 고른 적이 없을 때의 막의 투명도(시안 WSettings). 토큰(tokens.css)의 처음 값과 같습니다. */
export const DEFAULT_VEIL: VeilTransparency = { minimized: 80, maximized: 86 };

/** 막의 진하기를 적어 두는 CSS 변수의 이름. 막을 그리는 CSS(VoiceStage.module.css)가 읽습니다. */
export const VEIL_ALPHA_PROPERTIES: Record<VeilMode, string> = {
  minimized: "--frd-mark-film-alpha",
  maximized: "--frd-film-alpha",
};

/**
 * 값이 고를 수 있는 막의 투명도인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 범위 안의 정수이면 true
 */
export function isVeilPercent(value: unknown): value is number {
  if (typeof value !== "number" || !Number.isInteger(value)) {
    return false;
  }
  return value >= VEIL_TRANSPARENCY_MIN && value <= VEIL_TRANSPARENCY_MAX;
}

/**
 * 백엔드가 준 막의 투명도를 읽습니다.
 * @param {unknown} data - 막의 투명도의 JSON
 * @returns {VeilTransparency | null} 읽은 값. 모양이 다르면 null
 */
export function parseVeil(data: unknown): VeilTransparency | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const { minimized, maximized } = data as Record<string, unknown>;
  if (!isVeilPercent(minimized) || !isVeilPercent(maximized)) {
    return null;
  }
  return { minimized, maximized };
}

/**
 * 막의 투명도를 바꾸는 요청에서 아는 모드만 고릅니다. 모르는 항목이나 값이 있으면 받지 않습니다.
 * @param {unknown} data - 브라우저가 보낸 내용
 * @returns {Partial<VeilTransparency> | null} 바꿀 모드. 올바르지 않거나 비었으면 null
 */
export function sanitizeVeilPatch(data: unknown): Partial<VeilTransparency> | null {
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return null;
  }
  const patch: Partial<VeilTransparency> = {};
  for (const [name, value] of Object.entries(data)) {
    const mode = VEIL_MODES.find((candidate) => candidate === name);
    if (mode === undefined || !isVeilPercent(value)) {
      return null;
    }
    patch[mode] = value;
  }
  return Object.keys(patch).length === 0 ? null : patch;
}

/**
 * 막의 투명도를 막의 진하기(CSS의 alpha)로 바꿉니다.
 * @param {number} percent - 막의 투명도(퍼센트)
 * @returns {string} 0에서 0.5 사이의 진하기
 */
export function toVeilAlpha(percent: number): string {
  return ((100 - percent) / 100).toFixed(2);
}
