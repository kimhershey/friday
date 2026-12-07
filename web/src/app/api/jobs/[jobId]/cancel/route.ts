/**
 * @file route.ts
 * @description POST /api/jobs/{번호}/cancel — 작업의 취소를 요청합니다. 기다리던 작업은 바로 취소됩니다.
 * @module app/api/jobs/[jobId]/cancel/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { cancelJob } from "@/features/jobs/services/jobServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/jobs/[jobId]/cancel">;

/**
 * 작업 창의 "작업 취소" 단추를 백엔드에 전합니다.
 * @returns {Promise<Response>} 요청한 뒤의 작업
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { jobId } = await context.params;
  return backendResultToResponse(await cancelJob(requireUuid(jobId)), getServerStrings());
});
