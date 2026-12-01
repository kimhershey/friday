/**
 * @file route.ts
 * @description GET /api/memories — 기억 목록을 알립니다. POST — 직접 적은 기억을 넣습니다. 기억 창이 부릅니다.
 * @module app/api/memories/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { createMemory, fetchMemories } from "@/features/memory/services/memoryServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 기억을 새로 넣은 것부터 답합니다.
 * @returns {Promise<Response>} 기억 목록과 건수
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchMemories(), getServerStrings());
});

/**
 * 직접 적은 기억을 넣습니다. 같은 기억이 있으면 백엔드가 거절합니다.
 * @returns {Promise<Response>} 넣은 기억
 */
export const POST = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await createMemory(body), getServerStrings());
});
