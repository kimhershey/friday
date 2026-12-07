/**
 * @file audioServer.ts
 * @description 웹 서버 쪽에서 백엔드의 소리 장치 API(IF-02)를 부릅니다.
 * @module features/first-run/services/audioServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { AudioSelection } from "@/features/first-run/types/audio";

const AUDIO_DEVICES_PATH = "/audio/devices";
const AUDIO_TEST_TONE_PATH = "/audio/test-tone";

/**
 * 소리 장치의 상태를 묻습니다.
 * @returns {Promise<BackendResult>} 장치의 목록, 고른 장치, 마이크의 상태
 */
export function fetchAudioDevices(): Promise<BackendResult> {
  return requestBackendJson("GET", AUDIO_DEVICES_PATH);
}

/**
 * 쓸 장치를 바꿔 달라고 합니다.
 * @param {AudioSelection} selection - 걸러 낸 바꿀 장치
 * @returns {Promise<BackendResult>} 바꾼 뒤의 상태
 */
export function saveAudioDevices(selection: AudioSelection): Promise<BackendResult> {
  return requestBackendJson("PUT", AUDIO_DEVICES_PATH, { body: selection });
}

/**
 * 고른 스피커로 시험 소리를 내 달라고 합니다.
 * @returns {Promise<BackendResult>} 낸 소리의 길이
 */
export function playTestTone(): Promise<BackendResult> {
  return requestBackendJson("POST", AUDIO_TEST_TONE_PATH);
}
