/**
 * @file route.ts
 * @description GET /api/memories/settings — 기억 설정을 알립니다. PUT — 적은 항목만 바꿉니다.
 * @module app/api/memories/settings/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { fetchMemorySettings, saveMemorySettings } from "@/features/memory/services/memoryServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 기억 설정(자동으로 기억하기, 대답에 쓰기)을 답합니다.
 * @returns {Promise<Response>} 기억 설정
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchMemorySettings(), getServerStrings());
});

/**
 * 기억 설정에서 적은 항목만 바꿉니다.
 * @returns {Promise<Response>} 바뀐 기억 설정
 */
export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await saveMemorySettings(body), getServerStrings());
});
