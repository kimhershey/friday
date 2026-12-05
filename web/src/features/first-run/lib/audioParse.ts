/**
 * @file audioParse.ts
 * @description 소리 장치의 상태를 읽고, 브라우저가 보낸 장치 고르기를 걸러 냅니다. 모양이 다르면 받지 않습니다.
 * @module features/first-run/lib/audioParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  AUDIO_AVAILABILITIES,
  type AudioAvailability,
  type AudioDevices,
  type AudioSelection,
} from "@/features/first-run/types/audio";

/** 장치 이름 하나의 최대 길이(글자). 백엔드(shared/protocol/host_audio.py)와 같습니다. */
const DEVICE_NAME_MAX_CHARACTERS = 200;

/**
 * 값이 소리 장치를 볼 수 있는지의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isAvailability(value: unknown): value is AudioAvailability {
  return AUDIO_AVAILABILITIES.some((availability) => availability === value);
}

/**
 * 값이 글의 목록인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 모두 글이면 true
 */
function isTextList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

/**
 * 백엔드가 준 소리 장치의 상태를 읽습니다.
 * @param {unknown} data - 상태의 JSON
 * @returns {AudioDevices | null} 읽은 상태. 모양이 다르면 null
 */
export function parseAudioDevices(data: unknown): AudioDevices | null {
  if (!isRecord(data)) {
    return null;
  }
  const { availability, inputs, outputs, input, output } = data;
  const microphoneOpen = data.microphone_open;
  const microphoneLevel = data.microphone_level;
  if (!isAvailability(availability) || !isTextList(inputs) || !isTextList(outputs)) {
    return null;
  }
  if (typeof input !== "string" || typeof output !== "string") {
    return null;
  }
  if (typeof microphoneOpen !== "boolean" || typeof microphoneLevel !== "number") {
    return null;
  }
  return { availability, inputs, outputs, input, output, microphoneOpen, microphoneLevel };
}

/**
 * 시험 소리를 낸 결과에서 소리의 길이를 읽습니다.
 * @param {unknown} data - 결과의 JSON
 * @returns {number | null} 낸 소리의 길이(초). 모양이 다르면 null
 */
export function parseTestTone(data: unknown): number | null {
  if (!isRecord(data) || typeof data.seconds !== "number") {
    return null;
  }
  return data.seconds;
}

/**
 * 값이 장치의 이름으로 쓸 수 있는 글인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 너무 길지 않은 글이면 true
 */
function isDeviceName(value: unknown): value is string {
  return typeof value === "string" && value.length <= DEVICE_NAME_MAX_CHARACTERS;
}

/**
 * 브라우저가 보낸 장치 고르기에서 아는 항목만 남깁니다. 값은 백엔드와 호스트 에이전트가 다시 확인합니다.
 * @param {Record<string, unknown>} body - 요청의 JSON
 * @returns {AudioSelection | null} 걸러 낸 고르기. 바꿀 것이 없거나 모양이 다르면 null
 */
export function sanitizeAudioSelection(body: Record<string, unknown>): AudioSelection | null {
  const selection: AudioSelection = {};
  if (body.input !== undefined) {
    if (!isDeviceName(body.input)) {
      return null;
    }
    selection.input = body.input;
  }
  if (body.output !== undefined) {
    if (!isDeviceName(body.output)) {
      return null;
    }
    selection.output = body.output;
  }
  if (selection.input === undefined && selection.output === undefined) {
    return null;
  }
  return selection;
}
