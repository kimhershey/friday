/**
 * @file route.ts
 * @description POST /api/audio/test-tone — 고른 스피커로 시험 소리를 냅니다. 첫 설정 화면의 "시험 소리 듣기" 단추가 부릅니다.
 * @module app/api/audio/test-tone/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { playTestTone } from "@/features/first-run/services/audioServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 시험 소리를 내고, 낸 소리의 길이를 답합니다.
 * @returns {Promise<Response>} 낸 소리의 길이
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await playTestTone(), getServerStrings());
});
