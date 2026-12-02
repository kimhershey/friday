/**
 * @file route.ts
 * @description GET /api/tools — 등록된 내장 도구의 묶음과 기본 등급을 알립니다. 도구 창이 부릅니다.
 * @module app/api/tools/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchTools } from "@/features/tools/services/toolServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 등록된 내장 도구를 등록한 순서대로 답합니다.
 * @returns {Promise<Response>} 도구의 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchTools(), getServerStrings());
});
