/**
 * @file route.ts
 * @description GET /api/dataset-exports — 만든 학습 데이터 묶음의 목록을 알립니다. POST — 새 묶음을 만드는 작업을 등록합니다.
 * @module app/api/dataset-exports/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { createDatasetExport, fetchDatasetExports } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 묶음의 목록과 다음에 만들 버전을 답합니다.
 * @returns {Promise<Response>} 묶음의 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchDatasetExports(), getServerStrings());
});

/**
 * 새 묶음을 만들어 달라고 합니다. 파일은 작업 실행기가 만들고, 답은 만드는 중인 묶음입니다.
 * @returns {Promise<Response>} 만드는 중인 묶음
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await createDatasetExport(), getServerStrings());
});
