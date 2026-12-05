/**
 * @file audioClient.ts
 * @description 브라우저가 웹 서버(BFF)의 소리 장치 API를 부릅니다.
 * @module features/first-run/services/audioClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseAudioDevices, parseTestTone } from "@/features/first-run/lib/audioParse";
import type { AudioDevices, AudioSelection } from "@/features/first-run/types/audio";

const AUDIO_DEVICES_API_PATH = "/api/audio/devices";
const AUDIO_TEST_TONE_API_PATH = "/api/audio/test-tone";

/**
 * 소리 장치의 상태를 가져옵니다.
 * @returns {Promise<ApiResult<AudioDevices>>} 소리 장치의 상태 또는 오류 코드
 */
export async function requestAudioDevices(): Promise<ApiResult<AudioDevices>> {
  return parseResult(await requestJson(AUDIO_DEVICES_API_PATH), parseAudioDevices);
}

/**
 * 쓸 장치를 바꿉니다.
 * @param {AudioSelection} selection - 바꿀 장치
 * @returns {Promise<ApiResult<AudioDevices>>} 바꾼 뒤의 상태 또는 오류 코드
 */
export async function requestSelectAudioDevices(
  selection: AudioSelection,
): Promise<ApiResult<AudioDevices>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify(selection) };
  return parseResult(await requestJson(AUDIO_DEVICES_API_PATH, init), parseAudioDevices);
}

/**
 * 고른 스피커로 시험 소리를 냅니다. 소리가 다 난 뒤에 돌아옵니다.
 * @returns {Promise<ApiResult<number>>} 낸 소리의 길이(초) 또는 오류 코드
 */
export async function requestTestTone(): Promise<ApiResult<number>> {
  const init = { method: "POST" };
  return parseResult(await requestJson(AUDIO_TEST_TONE_API_PATH, init), parseTestTone);
}
