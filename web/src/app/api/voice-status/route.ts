/**
 * @file route.ts
 * @description GET /api/voice-status — 지금의 음성 상태와 화면 모드를 알립니다.
 * @module app/api/voice-status/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchVoiceStatus } from "@/features/voice-status/services/voiceStatusServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 음성 상태와 화면 모드를 답합니다.
 * @returns {Promise<Response>} 음성 상태와 화면 표시 상태
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchVoiceStatus(), getServerStrings());
});
