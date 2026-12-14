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
  type MonitorSize,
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
 * 값이 모니터 하나의 크기인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 너비와 높이가 1 이상의 정수면 true
 */
function isMonitorSize(value: unknown): value is MonitorSize {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const { width, height } = value as Record<string, unknown>;
  const isLength = (length: unknown): boolean => Number.isInteger(length) && Number(length) >= 1;
  return isLength(width) && isLength(height);
}

/**
 * 꽂혀 있는 모니터들의 크기를 읽습니다. 적지 않았으면(옛 백엔드) 알 수 없는 것으로 봅니다.
 * @param {unknown} value - 모니터들의 JSON
 * @returns {MonitorSize[] | null} 읽은 크기들. 모양이 다르면 null
 */
function parseMonitors(value: unknown): MonitorSize[] | null {
  if (value === undefined || value === null) {
    return [];
  }
  if (!Array.isArray(value) || !value.every(isMonitorSize)) {
    return null;
  }
  return value.map((monitor) => ({ width: monitor.width, height: monitor.height }));
}

/**
 * 한 모니터를 고르는 낱말과, 알려 준 크기를 짝짓습니다(UX-03).
 *
 * 꽂혀 있는 모니터만 고르게 하되, 지금 고른 모니터가 꽂혀 있지 않으면 그것도 목록에 남겨 고른 값이 보이게 합니다.
 * 크기를 알 수 없으면(옛 호스트 에이전트) 앞서처럼 주 모니터와 모니터 2를 내놓습니다.
 * @param {MonitorSize[]} monitors - 꽂혀 있는 모니터들의 크기. 주 모니터가 먼저
 * @param {MarkMonitor | null} chosen - 지금 고른 모니터
 * @returns {{ monitor: MarkMonitor; size: MonitorSize | null }[]} 고를 수 있는 모니터와 그 크기
 */
export function listMarkMonitors(
  monitors: MonitorSize[],
  chosen: MarkMonitor | null,
): { monitor: MarkMonitor; size: MonitorSize | null }[] {
  const knownCount = monitors.length === 0 ? 2 : monitors.length;
  return MARK_MONITORS.filter(
    (monitor, index) => index < knownCount || monitor === chosen,
  ).map((monitor) => ({
    monitor,
    size: monitors[MARK_MONITORS.indexOf(monitor)] ?? null,
  }));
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
  const monitors = parseMonitors(record.monitors);
  if (monitors === null) {
    return null;
  }
  return { availability, overFullscreen, captureIncluded, markMonitor, panelsOnTop, monitors };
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
