/**
 * @file voiceOutputClient.ts
 * @description 브라우저가 웹 서버(BFF)의 말하는 속도와 음량 설정 API를 부릅니다.
 * @module features/settings/services/voiceOutputClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseVoiceOutput, toVoiceOutputBody } from "@/features/settings/lib/voiceOutput";
import type { VoiceOutput, VoiceOutputPatch } from "@/features/settings/types/voiceOutput";

const VOICE_OUTPUT_API_PATH = "/api/settings/voice-output";

/**
 * 말하는 속도와 음량을 가져옵니다.
 * @returns {Promise<ApiResult<VoiceOutput>>} 말하는 방식의 설정 또는 오류 코드
 */
export async function requestVoiceOutput(): Promise<ApiResult<VoiceOutput>> {
  return parseResult(await requestJson(VOICE_OUTPUT_API_PATH), parseVoiceOutput);
}

/**
 * 말하는 속도와 음량에서 적은 항목만 바꿉니다.
 * @param {VoiceOutputPatch} patch - 바꿀 항목
 * @returns {Promise<ApiResult<VoiceOutput>>} 바뀐 설정 또는 오류 코드
 */
export async function requestSaveVoiceOutput(
  patch: VoiceOutputPatch,
): Promise<ApiResult<VoiceOutput>> {
  const init = {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(toVoiceOutputBody(patch)),
  };
  return parseResult(await requestJson(VOICE_OUTPUT_API_PATH, init), parseVoiceOutput);
}
