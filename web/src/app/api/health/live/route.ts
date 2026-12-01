/**
 * @file route.ts
 * @description GET /api/health/live — 웹 서버가 떠 있는지 알립니다. 프로세스 감시(SCH-WATCH)가 부릅니다.
 * @module app/api/health/live/route
 */

import { jsonOk } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";

/**
 * 웹 서버가 요청에 답하고 있음을 알립니다. 내부 정보는 담지 않습니다.
 * @returns {Promise<Response>} 떠 있으면 ok
 */
export const GET = withLocalApi(async () => jsonOk({ status: "ok" }));
