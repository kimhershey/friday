/**
 * @file windowPositionsServer.ts
 * @description 웹 서버 쪽에서 백엔드에 떠 있는 창을 옮긴 자리를 묻고, 기억시키고, 지우게 합니다(UI-17).
 * @module features/hud/services/windowPositionsServer
 */

import "server-only";

import type { WindowPosition } from "@/common/hooks/useWindowDrag";
import type { HostPlace } from "@/common/lib/hostWindow";
import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import { toShapeBody } from "@/features/hud/lib/windowShapes";
import type { WindowShape } from "@/features/hud/types/windowShapes";

const WINDOW_POSITIONS_PATH = "/settings/window-positions";
const WINDOW_PLACES_PATH = "/settings/window-positions/places";
const WINDOW_SHAPES_PATH = "/settings/window-positions/shapes";

/**
 * 기억해 둔 창의 자리를 묻습니다.
 * @returns {Promise<BackendResult>} 창마다의 자리
 */
export function fetchWindowPositions(): Promise<BackendResult> {
  return requestBackendJson("GET", WINDOW_POSITIONS_PATH);
}

/**
 * 창 하나를 옮긴 자리를 기억시킵니다.
 * @param {string} windowName - 확인된 창의 이름(백엔드의 이름)
 * @param {WindowPosition} position - 확인된 자리
 * @returns {Promise<BackendResult>} 바꾼 뒤의 자리들
 */
export function saveWindowPosition(
  windowName: string,
  position: WindowPosition,
): Promise<BackendResult> {
  const path = `${WINDOW_POSITIONS_PATH}/${encodeURIComponent(windowName)}`;
  return requestBackendJson("PUT", path, { body: position });
}

/**
 * 기억해 둔 자리를 모두 지웁니다.
 * @returns {Promise<BackendResult>} 빈 자리들
 */
export function clearWindowPositions(): Promise<BackendResult> {
  return requestBackendJson("DELETE", WINDOW_POSITIONS_PATH);
}

/**
 * 판마다 따로 띄운 창을 옮긴 자리를 묻습니다(UX-02).
 * @returns {Promise<BackendResult>} 창의 이름마다의 자리
 */
export function fetchWindowPlaces(): Promise<BackendResult> {
  return requestBackendJson("GET", WINDOW_PLACES_PATH);
}

/**
 * 따로 띄운 창 하나를 옮긴 자리를 기억시킵니다(UX-02).
 * @param {string} windowName - 확인된 창의 이름(백엔드의 이름)
 * @param {HostPlace} place - 확인된 자리
 * @returns {Promise<BackendResult>} 바꾼 뒤의 자리들
 */
export function saveWindowPlace(windowName: string, place: HostPlace): Promise<BackendResult> {
  const path = `${WINDOW_PLACES_PATH}/${encodeURIComponent(windowName)}`;
  return requestBackendJson("PUT", path, { body: place });
}

/**
 * 판마다 따로 띄운 창의 모양(접었는지, 바꾼 크기)을 묻습니다(UX-02).
 * @returns {Promise<BackendResult>} 창의 이름마다의 모양
 */
export function fetchWindowShapes(): Promise<BackendResult> {
  return requestBackendJson("GET", WINDOW_SHAPES_PATH);
}

/**
 * 따로 띄운 창 하나의 모양을 기억시킵니다(UX-02).
 * @param {string} windowName - 확인된 창의 이름(백엔드의 이름)
 * @param {WindowShape} shape - 확인된 모양
 * @returns {Promise<BackendResult>} 바꾼 뒤의 모양들
 */
export function saveWindowShape(windowName: string, shape: WindowShape): Promise<BackendResult> {
  const path = `${WINDOW_SHAPES_PATH}/${encodeURIComponent(windowName)}`;
  return requestBackendJson("PUT", path, { body: toShapeBody(shape) });
}
