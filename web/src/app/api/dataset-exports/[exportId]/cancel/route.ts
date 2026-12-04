/**
 * @file route.ts
 * @description POST /api/dataset-exports/{번호}/cancel — 만드는 중인 학습 데이터 묶음을 멈춥니다.
 * @module app/api/dataset-exports/[exportId]/cancel/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { cancelDatasetExport } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/dataset-exports/[exportId]/cancel">;

/**
 * 만드는 중인 묶음을 멈춥니다. 이미 끝난 묶음이면 그대로 답합니다.
 * @returns {Promise<Response>} 바뀐 묶음
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { exportId } = await context.params;
  const result = await cancelDatasetExport(requireUuid(exportId));
  return backendResultToResponse(result, getServerStrings());
});
