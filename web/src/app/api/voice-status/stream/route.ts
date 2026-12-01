/**
 * @file route.ts
 * @description GET /api/voice-status/stream — 음성 상태, 화면 모드, 소리 크기 측정값을 사건 스트림으로 전합니다.
 * @module app/api/voice-status/stream/route
 *
 * 백엔드가 내보내는 대로 그대로 흘려보냅니다. 브라우저가 연결을 끊으면 백엔드로 가는 연결도 끊깁니다.
 */

import { backendRejection, backendUnreachable } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { openVoiceStatusStream } from "@/features/voice-status/services/voiceStatusServer";
import { getServerStrings } from "@/i18n/server";

const STREAM_HEADERS = {
  "Content-Type": "text/event-stream; charset=utf-8",
  "Cache-Control": "no-store",
  "X-Accel-Buffering": "no",
} as const;

/**
 * 백엔드의 상태 스트림을 그대로 전합니다.
 * @returns {Promise<Response>} 사건 스트림. 열지 못했으면 JSON 오류
 */
export const GET = withLocalApi(async (request) => {
  const strings = getServerStrings();
  const result = await openVoiceStatusStream(request.signal);
  if (result.kind === "unreachable") {
    return backendUnreachable(strings);
  }
  if (result.kind === "rejected") {
    return backendRejection(result, strings);
  }
  return new Response(result.body, { headers: STREAM_HEADERS });
});
