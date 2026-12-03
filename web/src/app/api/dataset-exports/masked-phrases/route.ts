/**
 * @file route.ts
 * @description GET /api/dataset-exports/masked-phrases — 등록한 가릴 문구를 알립니다. PUT — 통째로 바꿉니다.
 * @module app/api/dataset-exports/masked-phrases/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { fetchMaskedPhrases, saveMaskedPhrases } from "@/features/feedback/services/exportServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 사용자가 등록한 가릴 문구를 답합니다.
 * @returns {Promise<Response>} 문구 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchMaskedPhrases(), getServerStrings());
});

/**
 * 가릴 문구를 통째로 바꿉니다.
 * @returns {Promise<Response>} 바뀐 문구 목록
 */
export const PUT = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await saveMaskedPhrases(body), getServerStrings());
});
