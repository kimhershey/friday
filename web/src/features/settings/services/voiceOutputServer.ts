/**
 * @file voiceOutputServer.ts
 * @description 웹 서버 쪽에서 백엔드의 말하는 속도와 음량 설정 API(IF-02)를 부릅니다.
 * @module features/settings/services/voiceOutputServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const VOICE_OUTPUT_PATH = "/settings/voice-output";

/**
 * 말하는 속도와 음량을 묻습니다.
 * @returns {Promise<BackendResult>} 말하는 속도와 음량
 */
export function fetchVoiceOutput(): Promise<BackendResult> {
  return requestBackendJson("GET", VOICE_OUTPUT_PATH);
}

/**
 * 말하는 속도와 음량에서 적은 항목만 바꿉니다.
 * @param {Record<string, unknown>} patch - 걸러 낸 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 설정
 */
export function saveVoiceOutput(patch: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", VOICE_OUTPUT_PATH, { body: patch });
}
