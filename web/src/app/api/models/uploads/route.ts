/**
 * @file route.ts
 * @description POST /api/models/uploads — 모델 파일을 올릴 수 있는 한 번 쓰는 표를 내줍니다(IF-10).
 * @module app/api/models/uploads/route
 *
 * 브라우저가 백엔드에 직접 닿는 길은 이 표로 파일을 올리는 것 하나입니다. 표는 이 PC의 같은 출처에서
 * 온 요청에만 내줍니다.
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { openModelUpload } from "@/features/models/services/modelsServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 가져올 모델을 등록하고 올리기 표를 답합니다.
 * @returns {Promise<Response>} 등록된 모델, 올릴 주소, 표
 */
export const POST = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await openModelUpload(body), getServerStrings());
});
