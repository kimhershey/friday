/**
 * @file voiceOutput.ts
 * @description 프라이데이가 말하는 속도와 음량, 글로 물은 답도 읽을지의 설정을 읽고, 바꾸는 요청의 내용을 만들고 거릅니다.
 * @module features/settings/lib/voiceOutput
 */

import {
  SPEECH_SPEED_LEVELS,
  SPEECH_VOLUME_LEVELS,
  type VoiceOutput,
  type VoiceOutputPatch,
} from "@/features/settings/types/voiceOutput";

/**
 * 값이 고를 수 있는 말하는 속도인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정해 둔 단계 가운데 하나면 true
 */
export function isSpeedLevel(value: unknown): value is number {
  return SPEECH_SPEED_LEVELS.some((level) => level === value);
}

/**
 * 값이 고를 수 있는 말하는 음량인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 정해 둔 단계 가운데 하나면 true
 */
export function isVolumeLevel(value: unknown): value is number {
  return SPEECH_VOLUME_LEVELS.some((level) => level === value);
}

/**
 * 음량의 단계를 퍼센트의 수로 옮깁니다.
 * @param {number} level - 음량의 단계(1이 100퍼센트)
 * @returns {number} 퍼센트의 수
 */
export function toVolumePercent(level: number): number {
  return Math.round(level * 100);
}

/**
 * 백엔드가 준 말하는 방식의 설정을 읽습니다.
 * @param {unknown} data - 설정의 JSON
 * @returns {VoiceOutput | null} 읽은 설정. 모양이 다르면 null
 */
export function parseVoiceOutput(data: unknown): VoiceOutput | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { speed, volume } = record;
  if (!isSpeedLevel(speed) || !isVolumeLevel(volume)) {
    return null;
  }
  if (typeof record.reads_typed_answers !== "boolean") {
    return null;
  }
  return { speed, volume, readsTypedAnswers: record.reads_typed_answers };
}

/**
 * 화면에서 바꾼 항목을 백엔드가 받는 이름의 요청 내용으로 옮깁니다.
 * @param {VoiceOutputPatch} patch - 바꿀 항목
 * @returns {Record<string, unknown>} 요청의 내용
 */
export function toVoiceOutputBody(patch: VoiceOutputPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.speed !== undefined) {
    body.speed = patch.speed;
  }
  if (patch.volume !== undefined) {
    body.volume = patch.volume;
  }
  if (patch.readsTypedAnswers !== undefined) {
    body.reads_typed_answers = patch.readsTypedAnswers;
  }
  return body;
}

/**
 * 한 항목의 값이 받을 수 있는 모양인지 확인합니다.
 * @param {string} name - 항목의 이름
 * @param {unknown} value - 항목의 값
 * @returns {boolean} 아는 항목이고 받을 수 있는 값이면 true
 */
function isPatchItemValid(name: string, value: unknown): boolean {
  if (name === "speed") {
    return isSpeedLevel(value);
  }
  if (name === "volume") {
    return isVolumeLevel(value);
  }
  if (name === "reads_typed_answers") {
    return typeof value === "boolean";
  }
  return false;
}

/**
 * 말하는 방식을 바꾸는 요청에서 아는 항목만 고릅니다. 모르는 항목이나 단계 밖의 값이 있으면 받지 않습니다.
 * @param {Record<string, unknown>} body - 브라우저가 보낸 내용
 * @returns {Record<string, unknown> | null} 백엔드로 넘길 내용. 올바르지 않거나 비었으면 null
 */
export function sanitizeVoiceOutputPatch(
  body: Record<string, unknown>,
): Record<string, unknown> | null {
  const entries = Object.entries(body);
  if (entries.length === 0) {
    return null;
  }
  const isValid = entries.every(([name, value]) => isPatchItemValid(name, value));
  return isValid ? Object.fromEntries(entries) : null;
}
