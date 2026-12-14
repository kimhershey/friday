/**
 * @file windowPositionsClient.ts
 * @description 브라우저에서 BFF에 떠 있는 창을 옮긴 자리를 묻고, 기억시키고, 처음 자리로 되돌리게 합니다(UI-17).
 * @module features/hud/services/windowPositionsClient
 */

import type { WindowPosition } from "@/common/hooks/useWindowDrag";
import type { HostPlace } from "@/common/lib/hostWindow";
import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseWindowPlaces, parseWindowPositions } from "@/features/hud/lib/windowPositions";
import { parseWindowShapes, toShapeBody } from "@/features/hud/lib/windowShapes";
import type { WindowPlacesMap, WindowPositions } from "@/features/hud/types/windowPositions";
import type { WindowShape, WindowShapesMap } from "@/features/hud/types/windowShapes";

const WINDOW_POSITIONS_API_PATH = "/api/settings/window-positions";
const WINDOW_PLACES_API_PATH = "/api/settings/window-places";
const WINDOW_SHAPES_API_PATH = "/api/settings/window-shapes";

/**
 * 기억해 둔 창의 자리를 가져옵니다.
 * @returns {Promise<ApiResult<WindowPositions>>} 창마다의 자리 또는 오류 코드
 */
export async function requestWindowPositions(): Promise<ApiResult<WindowPositions>> {
  return parseResult(await requestJson(WINDOW_POSITIONS_API_PATH), parseWindowPositions);
}

/**
 * 창 하나를 옮긴 자리를 기억시킵니다.
 * @param {string} windowName - 창의 이름(백엔드의 이름)
 * @param {WindowPosition} position - 옮긴 자리
 * @returns {Promise<ApiResult<WindowPositions>>} 바꾼 뒤의 자리들 또는 오류 코드
 */
export async function requestSaveWindowPosition(
  windowName: string,
  position: WindowPosition,
): Promise<ApiResult<WindowPositions>> {
  const path = `${WINDOW_POSITIONS_API_PATH}/${encodeURIComponent(windowName)}`;
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(position) };
  return parseResult(await requestJson(path, init), parseWindowPositions);
}

/**
 * 모든 창을 처음 자리로 되돌립니다.
 * @returns {Promise<ApiResult<WindowPositions>>} 빈 자리들 또는 오류 코드
 */
export async function requestResetWindowPositions(): Promise<ApiResult<WindowPositions>> {
  const init = { method: "DELETE" };
  return parseResult(await requestJson(WINDOW_POSITIONS_API_PATH, init), parseWindowPositions);
}

/**
 * 판마다 따로 띄운 창을 옮긴 자리를 가져옵니다(UX-02).
 * @returns {Promise<ApiResult<WindowPlacesMap>>} 창의 이름마다의 자리 또는 오류 코드
 */
export async function requestWindowPlaces(): Promise<ApiResult<WindowPlacesMap>> {
  return parseResult(await requestJson(WINDOW_PLACES_API_PATH), parseWindowPlaces);
}

/**
 * 따로 띄운 창 하나를 옮긴 자리를 기억시킵니다(UX-02).
 * @param {string} windowName - 창의 이름(백엔드의 이름)
 * @param {HostPlace} place - 옮긴 자리(실제 화소, 모든 모니터를 잇는 좌표)
 * @returns {Promise<ApiResult<WindowPlacesMap>>} 바꾼 뒤의 자리들 또는 오류 코드
 */
export async function requestSaveWindowPlace(
  windowName: string,
  place: HostPlace,
): Promise<ApiResult<WindowPlacesMap>> {
  const path = `${WINDOW_PLACES_API_PATH}/${encodeURIComponent(windowName)}`;
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(place) };
  return parseResult(await requestJson(path, init), parseWindowPlaces);
}

/**
 * 판마다 따로 띄운 창의 모양(접었는지, 바꾼 크기)을 가져옵니다(UX-02).
 * @returns {Promise<ApiResult<WindowShapesMap>>} 창의 이름마다의 모양 또는 오류 코드
 */
export async function requestWindowShapes(): Promise<ApiResult<WindowShapesMap>> {
  return parseResult(await requestJson(WINDOW_SHAPES_API_PATH), parseWindowShapes);
}

/**
 * 따로 띄운 창 하나의 모양을 기억시킵니다(UX-02).
 * @param {string} windowName - 창의 이름(백엔드의 이름)
 * @param {WindowShape} shape - 접었는지와 바꾼 크기
 * @returns {Promise<ApiResult<WindowShapesMap>>} 바꾼 뒤의 모양들 또는 오류 코드
 */
export async function requestSaveWindowShape(
  windowName: string,
  shape: WindowShape,
): Promise<ApiResult<WindowShapesMap>> {
  const path = `${WINDOW_SHAPES_API_PATH}/${encodeURIComponent(windowName)}`;
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(toShapeBody(shape)) };
  return parseResult(await requestJson(path, init), parseWindowShapes);
}
