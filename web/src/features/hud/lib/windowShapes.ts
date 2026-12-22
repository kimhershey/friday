/**
 * @file windowShapes.ts
 * @description 판마다 따로 띄운 창의 모양(접었는지, 바꾼 크기)을 읽고 거르고, 보낼 모양으로 바꿉니다(UX-02).
 * @module features/hud/lib/windowShapes
 */

import { isWindowName } from "@/features/hud/lib/windowPositions";
import type { WindowShape, WindowShapesMap } from "@/features/hud/types/windowShapes";

/** 접고 크기를 바꿀 수 있는 판의 이름. 백엔드(shared/domain/display.py의 SHAPED_WINDOW_NAMES)와 같습니다. */
const SHAPED_PANEL_IDS: readonly string[] = [
  "system",
  "recent",
  "chat",
  "side_jobs",
  "side_activity",
];

/** 창의 크기로 받는 값의 한도(CSS 화소). 백엔드와 같습니다. */
export const WINDOW_SIZE_MIN = 120;
export const WINDOW_SIZE_MAX = 8_000;

/** 접지도 크기를 바꾸지도 않은 처음 모양. */
export const DEFAULT_WINDOW_SHAPE: WindowShape = {
  isFolded: false,
  isExpanded: false,
  size: null,
};

const KNOWN_ITEMS: readonly string[] = ["is_folded", "is_expanded", "width", "height"];

/**
 * 값이 모양을 기억하는 창의 이름(백엔드의 이름)인지 확인합니다.
 * @param {string} name - 확인할 이름
 * @returns {boolean} 메뉴, 기능 창, 제목 줄이 있는 판의 이름이면 true
 */
export function isShapedWindowName(name: string): boolean {
  return isWindowName(name) || SHAPED_PANEL_IDS.includes(name);
}

/**
 * 값이 창의 너비나 높이로 쓸 수 있는 수인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 한도 안의 정수면 true
 */
function isWindowLength(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= WINDOW_SIZE_MIN &&
    value <= WINDOW_SIZE_MAX
  );
}

/**
 * 창 하나의 모양을 읽습니다. 아는 항목만 있어야 하고, 적지 않은 항목은 처음 값입니다.
 * 크기는 너비와 높이가 모두 있을 때만 바꾼 것으로 봅니다.
 * @param {unknown} data - 모양의 JSON
 * @returns {WindowShape | null} 읽은 모양. 모양이 다르면 null
 */
export function parseWindowShape(data: unknown): WindowShape | null {
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return null;
  }
  const record = data as Record<string, unknown>;
  if (!Object.keys(record).every((name) => KNOWN_ITEMS.includes(name))) {
    return null;
  }
  const isFolded = record.is_folded ?? false;
  const isExpanded = record.is_expanded ?? false;
  const width = record.width ?? null;
  const height = record.height ?? null;
  if (typeof isFolded !== "boolean" || typeof isExpanded !== "boolean") {
    return null;
  }
  if ((width !== null && !isWindowLength(width)) || (height !== null && !isWindowLength(height))) {
    return null;
  }
  const size = width !== null && height !== null ? { width, height } : null;
  return { isFolded, isExpanded, size };
}

/**
 * 백엔드가 준 창의 모양들을 읽습니다. 모르는 창의 모양은 건너뜁니다.
 * @param {unknown} data - 모양들의 JSON
 * @returns {WindowShapesMap | null} 창의 이름마다의 모양. 모양이 다르면 null
 */
export function parseWindowShapes(data: unknown): WindowShapesMap | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const raw = (data as Record<string, unknown>).shapes;
  if (typeof raw !== "object" || raw === null) {
    return null;
  }
  const shapes: Record<string, WindowShape> = {};
  for (const [name, item] of Object.entries(raw)) {
    const shape = parseWindowShape(item);
    if (shape === null) {
      return null;
    }
    if (isShapedWindowName(name)) {
      shapes[name] = shape;
    }
  }
  return shapes;
}

/**
 * 모양이 처음 모양(접지 않았고 크기도 바꾸지 않음)인지 확인합니다.
 * @param {WindowShape} shape - 확인할 모양
 * @returns {boolean} 처음 모양이면 true
 */
export function isDefaultShape(shape: WindowShape): boolean {
  return !shape.isFolded && !shape.isExpanded && shape.size === null;
}

/**
 * 창 하나의 모양을 바꾼 모양들을 만듭니다. 처음 모양으로 돌아간 창은 빼 둡니다(백엔드도 지움).
 * @param {WindowShapesMap} shapes - 지금의 모양들
 * @param {string} name - 바꿀 창의 이름
 * @param {WindowShape} shape - 그 창의 새 모양
 * @returns {WindowShapesMap} 바꾼 모양들
 */
export function withShape(
  shapes: WindowShapesMap,
  name: string,
  shape: WindowShape,
): WindowShapesMap {
  const others = Object.entries(shapes).filter(([other]) => other !== name);
  const rest: WindowShapesMap = Object.fromEntries(others);
  return isDefaultShape(shape) ? rest : { ...rest, [name]: shape };
}

/**
 * 창의 모양을 백엔드에 보낼 모양으로 바꿉니다.
 * @param {WindowShape} shape - 접었는지와 바꾼 크기
 * @returns {Record<string, unknown>} 요청의 본문
 */
export function toShapeBody(shape: WindowShape): Record<string, unknown> {
  return {
    is_folded: shape.isFolded,
    is_expanded: shape.isExpanded,
    width: shape.size?.width ?? null,
    height: shape.size?.height ?? null,
  };
}
