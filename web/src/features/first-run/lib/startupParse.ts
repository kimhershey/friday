/**
 * @file startupParse.ts
 * @description 자동 시작의 상태를 읽고, 브라우저가 보낸 바꿀 설정을 걸러 백엔드에 보낼 모양으로 만듭니다. 모양이 다르면 받지 않습니다.
 * @module features/first-run/lib/startupParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  STARTUP_AVAILABILITIES,
  SWITCH_STATES,
  type StartupAvailability,
  type StartupPatch,
  type StartupStatus,
  type SwitchState,
} from "@/features/first-run/types/startup";
import { SCREEN_MODES, type ScreenMode } from "@/features/voice-status/types/voiceStatus";

/**
 * 값이 Windows의 설정을 볼 수 있는지의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isAvailability(value: unknown): value is StartupAvailability {
  return STARTUP_AVAILABILITIES.some((availability) => availability === value);
}

/**
 * 값이 켜고 끄는 설정의 상태의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isSwitchState(value: unknown): value is SwitchState {
  return SWITCH_STATES.some((state) => state === value);
}

/**
 * 값이 화면 모드의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isScreenMode(value: unknown): value is ScreenMode {
  return SCREEN_MODES.some((mode) => mode === value);
}

/**
 * 백엔드가 준 자동 시작의 상태를 읽습니다.
 * @param {unknown} data - 상태의 JSON
 * @returns {StartupStatus | null} 읽은 상태. 모양이 다르면 null
 */
export function parseStartupStatus(data: unknown): StartupStatus | null {
  if (!isRecord(data)) {
    return null;
  }
  const { availability, autostart } = data;
  const wakeTimers = data.wake_timers;
  const autoLogin = data.auto_login;
  const startMode = data.start_mode;
  if (!isAvailability(availability) || !isScreenMode(startMode)) {
    return null;
  }
  if (!isSwitchState(autostart) || !isSwitchState(wakeTimers) || !isSwitchState(autoLogin)) {
    return null;
  }
  return { availability, autostart, wakeTimers, autoLogin, startMode };
}

/**
 * 바꿀 설정을 백엔드에 보낼 모양으로 만듭니다.
 * @param {StartupPatch} patch - 바꿀 설정
 * @returns {Record<string, unknown>} 백엔드의 이름으로 적은 요청
 */
export function toStartupBody(patch: StartupPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.autostart !== undefined) {
    body.autostart = patch.autostart;
  }
  if (patch.wakeTimers !== undefined) {
    body.wake_timers = patch.wakeTimers;
  }
  if (patch.startMode !== undefined) {
    body.start_mode = patch.startMode;
  }
  return body;
}

/**
 * 브라우저가 보낸 바꿀 설정에서 아는 항목만 남깁니다. 값은 백엔드가 다시 확인합니다.
 * @param {Record<string, unknown>} body - 요청의 JSON(백엔드의 이름)
 * @returns {Record<string, unknown> | null} 걸러 낸 요청. 바꿀 것이 없거나 모양이 다르면 null
 */
export function sanitizeStartupBody(body: Record<string, unknown>): Record<string, unknown> | null {
  const kept: Record<string, unknown> = {};
  if (body.autostart !== undefined) {
    if (typeof body.autostart !== "boolean") {
      return null;
    }
    kept.autostart = body.autostart;
  }
  if (body.wake_timers !== undefined) {
    if (typeof body.wake_timers !== "boolean") {
      return null;
    }
    kept.wake_timers = body.wake_timers;
  }
  if (body.start_mode !== undefined) {
    if (!isScreenMode(body.start_mode)) {
      return null;
    }
    kept.start_mode = body.start_mode;
  }
  if (Object.keys(kept).length === 0) {
    return null;
  }
  return kept;
}
