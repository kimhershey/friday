/**
 * @file listening.ts
 * @description 듣기 설정(호출어 감도, 이어서 듣는 시간)을 읽고, 바꾸는 요청의 내용을 거르고, 고르는 칸의 값을 만듭니다.
 * @module features/settings/lib/listening
 */

import {
  FOLLOW_UP_MAX_SECONDS,
  LISTENING_AVAILABILITIES,
  WAKE_SENSITIVITIES,
  type ListeningAvailability,
  type ListeningPatch,
  type ListeningSettings,
  type WakeSensitivity,
} from "@/features/settings/types/listening";

/**
 * 값이 호출어 감도의 단계인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정해 둔 단계 가운데 하나면 true
 */
export function isWakeSensitivity(value: unknown): value is WakeSensitivity {
  return WAKE_SENSITIVITIES.some((level) => level === value);
}

/**
 * 값이 이어서 듣는 시간으로 쓸 수 있는 초인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 0부터 한도까지의 수면 true
 */
function isFollowUpSeconds(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isFinite(value) &&
    value >= 0 &&
    value <= FOLLOW_UP_MAX_SECONDS
  );
}

/** 값이 듣기 설정을 볼 수 있는지의 낱말인지 확인합니다. */
function isAvailability(value: unknown): value is ListeningAvailability {
  return LISTENING_AVAILABILITIES.some((word) => word === value);
}

/**
 * 백엔드가 준 듣기 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {ListeningSettings | null} 읽은 설정. 모양이 다르면 null
 */
export function parseListeningSettings(data: unknown): ListeningSettings | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { availability } = record;
  const sensitivity = record.wake_sensitivity;
  const followUp = record.follow_up_seconds;
  const choices = record.follow_up_choices;
  const lowersOtherSounds = record.lowers_other_sounds;

  // 낱말과 고를 수 있는 값의 모양을 확인합니다.
  if (!isAvailability(availability) || !Array.isArray(choices)) {
    return null;
  }
  if (!choices.every(isFollowUpSeconds)) {
    return null;
  }
  // 값은 볼 수 없을 때 비어 있습니다.
  const hasSensitivity = sensitivity === null || isWakeSensitivity(sensitivity);
  const hasFollowUp = followUp === null || isFollowUpSeconds(followUp);
  const hasOtherSounds = lowersOtherSounds === null || typeof lowersOtherSounds === "boolean";
  if (!hasSensitivity || !hasFollowUp || !hasOtherSounds) {
    return null;
  }
  return {
    availability,
    wakeSensitivity: sensitivity,
    followUpSeconds: followUp,
    followUpChoices: choices,
    lowersOtherSounds,
  };
}

/**
 * 바꿀 항목을 백엔드의 낱말로 옮깁니다.
 * @param {ListeningPatch} patch - 바꿀 항목
 * @returns {Record<string, unknown>} BFF로 보낼 내용
 */
export function toListeningBody(patch: ListeningPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.wakeSensitivity !== undefined) {
    body.wake_sensitivity = patch.wakeSensitivity;
  }
  if (patch.followUpSeconds !== undefined) {
    body.follow_up_seconds = patch.followUpSeconds;
  }
  if (patch.lowersOtherSounds !== undefined) {
    body.lowers_other_sounds = patch.lowersOtherSounds;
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
  if (name === "wake_sensitivity") {
    return isWakeSensitivity(value);
  }
  if (name === "follow_up_seconds") {
    return isFollowUpSeconds(value) && Number.isInteger(value);
  }
  if (name === "lowers_other_sounds") {
    return typeof value === "boolean";
  }
  return false;
}

/**
 * 듣기 설정을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 쓸 수 없는 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizeListeningPatch(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const entries = Object.entries(body);
  if (entries.length === 0) {
    return null;
  }
  const isValid = entries.every(([name, value]) => isPatchItemValid(name, value));
  return isValid ? Object.fromEntries(entries) : null;
}

/**
 * 이어서 듣는 시간을 고르는 칸에 넣을 값을 만듭니다. 지금 값이 고를 수 있는 값에 없으면
 * (환경변수로 다른 값을 둠) 그 값도 넣어 보이게 합니다.
 * @param {readonly number[]} choices - 고를 수 있는 시간(초)
 * @param {number | null} current - 지금 값
 * @returns {number[]} 작은 것부터 놓은 시간(초). 0(이어서 듣지 않음)은 맨 뒤에 둡니다.
 */
export function followUpOptions(choices: readonly number[], current: number | null): number[] {
  const values = new Set<number>(choices);
  if (current !== null) {
    values.add(current);
  }
  const positive = [...values].filter((value) => value > 0).sort((a, b) => a - b);
  return values.has(0) ? [...positive, 0] : positive;
}
