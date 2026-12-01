/**
 * @file route.ts
 * @description GET /api/health — 구성 요소의 상태를 알립니다. 주 화면의 시스템 판이 부릅니다.
 * @module app/api/health/route
 */

import { jsonOk } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchSystemStatus } from "@/features/hud/services/systemStatusServer";

/**
 * 웹 서버, 백엔드, 데이터베이스, 호스트 에이전트의 상태를 답합니다.
 * @returns {Promise<Response>} 구성 요소별 상태
 */
export const GET = withLocalApi(async () => {
  const status = await fetchSystemStatus();
  return jsonOk(status);
});
