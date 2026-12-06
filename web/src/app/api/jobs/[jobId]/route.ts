/**
 * @file route.ts
 * @description GET /api/jobs/{번호} — 작업 한 건과 그 진행 기록을 알립니다.
 * @module app/api/jobs/[jobId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { fetchJob } from "@/features/jobs/services/jobServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/jobs/[jobId]">;

/**
 * 작업 한 건과 그 진행 기록을 답합니다.
 * @returns {Promise<Response>} 작업과 진행 기록
 */
export const GET = withLocalApi<Context>(async (_request, context) => {
  const { jobId } = await context.params;
  return backendResultToResponse(await fetchJob(requireUuid(jobId)), getServerStrings());
});
