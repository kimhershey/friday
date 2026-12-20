/**
 * @file startupView.ts
 * @description 자동 시작의 상태를 화면에 적을 값으로 바꿉니다: 줄의 색 고르기, 켜고 끄는 칸을 쓸 수 있는지 보기.
 * @module features/first-run/lib/startupView
 */

import type { RowTone } from "@/features/first-run/lib/setupView";
import type { StartupStatus, SwitchState } from "@/features/first-run/types/startup";

const SWITCH_TONES: Readonly<Record<SwitchState, RowTone>> = {
  on: "ok",
  off: "warn",
  unknown: "muted",
};

/**
 * 켜고 끄는 설정의 상태에 입힐 색을 고릅니다. 켜져 있어야 좋은 설정에 씁니다.
 * @param {SwitchState} state - 설정의 상태
 * @returns {RowTone} 값의 색
 */
export function switchTone(state: SwitchState): RowTone {
  return SWITCH_TONES[state];
}

/**
 * 자동 시작이 꺼져 있는 것이 확인됐는지 봅니다. 마지막 확인의 안내에서 "PC를 켜면 바로 시작합니다"를 뺄지 고르는 데 씁니다.
 * @param {StartupStatus | null} status - 자동 시작의 상태. 아직 읽지 못했으면 null
 * @returns {boolean} 꺼져 있다고 읽었으면 true. 켜져 있거나 읽지 못했으면 false
 */
export function isAutostartOff(status: StartupStatus | null): boolean {
  return status !== null && status.autostart === "off";
}

/** 마지막 확인의 안내 종류: 로그인 없이 시작, 로그인한 뒤에 시작, 자동 시작 없음. */
export type ConfirmNoteKind = "note" | "noteAfterLogin" | "noteWithoutAutostart";

/**
 * 마지막 확인의 안내에 어느 글을 쓸지 고릅니다.
 *
 * 자동 시작이 꺼졌으면 "PC를 켜면 시작합니다"를 빼고, 자동 시작은 켜졌지만 Windows의 자동 로그인이
 * 꺼져 있다고 읽었으면 "로그인 없이"가 아니라 "로그인하면"으로 알립니다.
 * @param {StartupStatus | null} status - 자동 시작의 상태. 아직 읽지 못했으면 null
 * @returns {ConfirmNoteKind} 안내 글의 i18n 키(firstRun.confirm 아래)
 */
export function confirmNoteKind(status: StartupStatus | null): ConfirmNoteKind {
  if (isAutostartOff(status)) {
    return "noteWithoutAutostart";
  }
  if (status !== null && status.autoLogin === "off") {
    return "noteAfterLogin";
  }
  return "note";
}

/**
 * Windows의 설정을 켜고 끌 수 있는지 봅니다. 호스트 에이전트가 읽은 값이 있을 때만 됩니다.
 * @param {StartupStatus | null} status - 자동 시작의 상태. 아직 읽지 못했으면 null
 * @param {SwitchState} state - 그 설정의 상태
 * @returns {boolean} 바꿀 수 있으면 true
 */
export function canSwitch(status: StartupStatus | null, state: SwitchState): boolean {
  return status !== null && status.availability === "ready" && state !== "unknown";
}
