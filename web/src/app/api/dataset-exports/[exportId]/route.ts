/**
 * @file route.ts
 * @description DELETE /api/dataset-exports/{번호} — 학습 데이터 묶음의 파일을 지우고 목록에서 뺍니다.
 * @module app/api/dataset-exports/[exportId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteDatasetExport } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/dataset-exports/[exportId]">;

/**
 * 묶음 하나를 지웁니다. 만드는 중인 묶음은 지우지 못합니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { exportId } = await context.params;
  const result = await deleteDatasetExport(requireUuid(exportId));
  return backendResultToResponse(result, getServerStrings());
});
