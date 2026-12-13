/**
 * @file windowPositions.ts
 * @description 떠 있는 창을 옮긴 자리의 읽기와 거르기 — 백엔드의 창 이름과 이 화면의 창 이름을 맞춥니다(UI-17).
 * @module features/hud/lib/windowPositions
 */

import type { WindowPosition } from "@/common/hooks/useWindowDrag";
import type { HostPlace } from "@/common/lib/hostWindow";
import { PANEL_IDS } from "@/common/lib/screenView";
import {
  WINDOW_POSITION_MAX,
  type FloatingWindowId,
  type WindowPlacesMap,
  type WindowPositions,
} from "@/features/hud/types/windowPositions";
import { WINDOW_BY_COMMAND_NAME } from "@/features/hud/types/windows";

/** 백엔드가 부르는 메뉴 창의 이름. */
const MENU_NAME = "menu";

/**
 * 백엔드가 부르는 창의 이름을 이 화면의 창 이름으로 옮깁니다.
 * @param {string} name - 백엔드의 창 이름
 * @returns {FloatingWindowId | null} 이 화면의 창 이름. 모르는 이름이면 null
 */
function toWindowId(name: string): FloatingWindowId | null {
  if (name === MENU_NAME) {
    return "menu";
  }
  return Object.hasOwn(WINDOW_BY_COMMAND_NAME, name) ? WINDOW_BY_COMMAND_NAME[name] : null;
}

/**
 * 이 화면의 창 이름을 백엔드가 부르는 이름으로 옮깁니다.
 * @param {FloatingWindowId} windowId - 이 화면의 창 이름
 * @returns {string | null} 백엔드의 창 이름. 자리를 기억하지 않는 창이면 null
 */
export function toWindowName(windowId: FloatingWindowId): string | null {
  if (windowId === "menu") {
    return MENU_NAME;
  }
  const names = Object.keys(WINDOW_BY_COMMAND_NAME);
  return names.find((name) => WINDOW_BY_COMMAND_NAME[name] === windowId) ?? null;
}

/**
 * 값이 자리의 좌표로 쓸 수 있는 수인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 0부터 한도까지의 정수면 true
 */
function isCoordinate(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 0 &&
    value <= WINDOW_POSITION_MAX
  );
}

/**
 * 자리 하나를 읽습니다. 아는 항목(x, y)만 있어야 합니다.
 * @param {unknown} data - 자리의 JSON
 * @returns {WindowPosition | null} 읽은 자리. 모양이 다르면 null
 */
export function parseWindowPosition(data: unknown): WindowPosition | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const hasOnlyKnownItems = Object.keys(record).every((name) => name === "x" || name === "y");
  if (!hasOnlyKnownItems || !isCoordinate(record.x) || !isCoordinate(record.y)) {
    return null;
  }
  return { x: record.x, y: record.y };
}

/**
 * 백엔드가 준 창의 자리들을 읽습니다. 이 화면이 모르는 창의 자리는 건너뜁니다.
 * @param {unknown} data - 자리들의 JSON
 * @returns {WindowPositions | null} 창마다의 자리. 모양이 다르면 null
 */
export function parseWindowPositions(data: unknown): WindowPositions | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const raw = (data as Record<string, unknown>).positions;
  if (typeof raw !== "object" || raw === null) {
    return null;
  }

  const positions: WindowPositions = {};
  for (const [name, item] of Object.entries(raw)) {
    const windowId = toWindowId(name);
    const position = parseWindowPosition(item);
    if (position === null) {
      return null;
    }
    if (windowId !== null) {
      positions[windowId] = position;
    }
  }
  return positions;
}

/**
 * 화면이 잰 자리를 기억할 수 있는 값(한도 안의 정수)으로 맞춥니다.
 * @param {WindowPosition} position - 화면이 잰 자리
 * @returns {WindowPosition} 맞춘 자리
 */
export function toStoredPosition(position: WindowPosition): WindowPosition {
  const fit = (value: number): number =>
    Math.min(Math.max(Math.round(value), 0), WINDOW_POSITION_MAX);
  return { x: fit(position.x), y: fit(position.y) };
}

/**
 * 값이 자리를 기억하는 창의 백엔드 이름인지 확인합니다.
 * @param {string} name - 확인할 이름
 * @returns {boolean} 메뉴나 기능 창의 이름이면 true
 */
export function isWindowName(name: string): boolean {
  return toWindowId(name) !== null;
}

/** 메뉴와 기능 창을 함께 보이는 창의 이름. 그 안에 보이는 메뉴나 기능 창의 이름으로 자리를 기억합니다. */
const SHARED_PANEL_ID = "float";

/**
 * 값이 따로 띄운 창의 자리를 기억하는 이름(백엔드의 이름)인지 확인합니다(UX-02).
 * @param {string} name - 확인할 이름
 * @returns {boolean} 메뉴, 기능 창, 판의 이름이면 true
 */
export function isPlacedWindowName(name: string): boolean {
  if (isWindowName(name)) {
    return true;
  }
  return PANEL_IDS.some((panelId) => panelId === name && panelId !== SHARED_PANEL_ID);
}

/**
 * 값이 따로 띄운 창의 자리의 좌표로 쓸 수 있는 수인지 확인합니다. 주 모니터의 왼쪽이나 위에서는 음수입니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 한도 안의 정수면 true
 */
function isDesktopCoordinate(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && Math.abs(value) <= WINDOW_POSITION_MAX;
}

/**
 * 따로 띄운 창의 자리 하나를 읽습니다. 아는 항목(x, y)만 있어야 합니다.
 * @param {unknown} data - 자리의 JSON
 * @returns {HostPlace | null} 읽은 자리. 모양이 다르면 null
 */
export function parseWindowPlace(data: unknown): HostPlace | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const hasOnlyKnownItems = Object.keys(record).every((name) => name === "x" || name === "y");
  if (!hasOnlyKnownItems || !isDesktopCoordinate(record.x) || !isDesktopCoordinate(record.y)) {
    return null;
  }
  return { x: record.x, y: record.y };
}

/**
 * 백엔드가 준 따로 띄운 창의 자리들을 읽습니다. 모르는 창의 자리는 건너뜁니다.
 * @param {unknown} data - 자리들의 JSON
 * @returns {WindowPlacesMap | null} 창의 이름마다의 자리. 모양이 다르면 null
 */
export function parseWindowPlaces(data: unknown): WindowPlacesMap | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const raw = (data as Record<string, unknown>).places;
  if (typeof raw !== "object" || raw === null) {
    return null;
  }

  const places: Record<string, HostPlace> = {};
  for (const [name, item] of Object.entries(raw)) {
    const place = parseWindowPlace(item);
    if (place === null) {
      return null;
    }
    if (isPlacedWindowName(name)) {
      places[name] = place;
    }
  }
  return places;
}
