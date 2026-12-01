/**
 * @file route.ts
 * @description POST /api/voice-session/stop — 프라이데이의 말하기와 답 만들기를 멈춥니다(정지 단추).
 * @module app/api/voice-session/stop/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { stopVoiceTurn } from "@/features/voice-status/services/voiceStatusServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 말하기와 답 만들기를 멈춥니다. 하던 것이 없으면 아무 일도 일어나지 않습니다.
 * @returns {Promise<Response>} 내용 없는 성공
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await stopVoiceTurn(), getServerStrings());
});
