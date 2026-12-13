/**
 * @file displayOptions.ts
 * @description 표시 창의 설정(전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함, 마크를 띄울 모니터, 판을 늘 위에 두기)을 읽고, 바꾸는 요청의 내용을 거릅니다.
 * @module features/settings/lib/displayOptions
 */

import {
  DISPLAY_OPTIONS_AVAILABILITIES,
  MARK_MONITORS,
  type DisplayOptions,
  type DisplayOptionsAvailability,
  type DisplayOptionsPatch,
  type MarkMonitor,
} from "@/features/settings/types/displayOptions";

/**
 * 값이 마크를 띄울 모니터의 낱말인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정해 둔 낱말 가운데 하나면 true
 */
export function isMarkMonitor(value: unknown): value is MarkMonitor {
  return MARK_MONITORS.some((monitor) => monitor === value);
}

/** 값이 표시 창의 설정을 볼 수 있는지의 낱말인지 확인합니다. */
function isAvailability(value: unknown): value is DisplayOptionsAvailability {
  return DISPLAY_OPTIONS_AVAILABILITIES.some((word) => word === value);
}

/** 값이 켜고 끄는 값이거나, 볼 수 없어 비어 있는지 확인합니다. */
function isFlagOrEmpty(value: unknown): value is boolean | null {
  return value === null || typeof value === "boolean";
}

/**
 * 백엔드가 준 표시 창의 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {DisplayOptions | null} 읽은 설정. 모양이 다르면 null
 */
export function parseDisplayOptions(data: unknown): DisplayOptions | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { availability } = record;
  const overFullscreen = record.over_fullscreen;
  const captureIncluded = record.capture_included;
  const markMonitor = record.mark_monitor;
  const panelsOnTop = record.panels_on_top;

  // 낱말과 값의 모양을 확인합니다. 값은 볼 수 없을 때 비어 있습니다.
  if (!isAvailability(availability)) {
    return null;
  }
  if (!isFlagOrEmpty(overFullscreen) || !isFlagOrEmpty(captureIncluded)) {
    return null;
  }
  if (!isFlagOrEmpty(panelsOnTop)) {
    return null;
  }
  if (markMonitor !== null && !isMarkMonitor(markMonitor)) {
    return null;
  }
  return { availability, overFullscreen, captureIncluded, markMonitor, panelsOnTop };
}

/**
 * 바꿀 항목을 백엔드의 낱말로 옮깁니다.
 * @param {DisplayOptionsPatch} patch - 바꿀 항목
 * @returns {Record<string, unknown>} BFF로 보낼 내용
 */
export function toDisplayOptionsBody(patch: DisplayOptionsPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.overFullscreen !== undefined) {
    body.over_fullscreen = patch.overFullscreen;
  }
  if (patch.captureIncluded !== undefined) {
    body.capture_included = patch.captureIncluded;
  }
  if (patch.markMonitor !== undefined) {
    body.mark_monitor = patch.markMonitor;
  }
  if (patch.panelsOnTop !== undefined) {
    body.panels_on_top = patch.panelsOnTop;
  }
  return body;
}

/**
 * 한 항목의 값이 받을 수 있는 모양인지 확인합니다.
 * @param {string} name - 항목의 이름
 * @param {unknown} value - 항목의 값
 * @returns {boolean} 아는 항목이고 쓸 수 있는 값이면 true
 */
function isPatchItemValid(name: string, value: unknown): boolean {
  if (name === "over_fullscreen" || name === "capture_included" || name === "panels_on_top") {
    return typeof value === "boolean";
  }
  if (name === "mark_monitor") {
    return isMarkMonitor(value);
  }
  return false;
}

/**
 * 표시 창의 설정을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 쓸 수 없는 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizeDisplayOptionsPatch(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const entries = Object.entries(body);
  if (entries.length === 0) {
    return null;
  }
  const isValid = entries.every(([name, value]) => isPatchItemValid(name, value));
  return isValid ? Object.fromEntries(entries) : null;
}
