/**
 * @file route.ts
 * @description GET /api/jobs — 작업 큐의 작업을 알립니다. 끝나지 않은 작업이 앞에 옵니다. 작업 창이 부릅니다.
 * @module app/api/jobs/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchJobs } from "@/features/jobs/services/jobServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 작업의 목록을 답합니다.
 * @returns {Promise<Response>} 작업과 끝나지 않은 작업의 수
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchJobs(), getServerStrings());
});
