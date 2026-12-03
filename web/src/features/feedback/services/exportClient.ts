/**
 * @file exportClient.ts
 * @description 브라우저가 웹 서버(BFF)의 학습 데이터 내보내기 API를 부릅니다.
 * @module features/feedback/services/exportClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseExportPreview, parseMaskedPhrases } from "@/features/feedback/lib/exportParse";
import type { ExportPreview } from "@/features/feedback/types/export";

const PREVIEW_PATH = "/api/dataset-exports/preview";
const PHRASES_PATH = "/api/dataset-exports/masked-phrases";

/**
 * 내보내기 전의 미리 보기를 가져옵니다.
 * @returns {Promise<ApiResult<ExportPreview>>} 미리 보기 또는 오류 코드
 */
export async function requestExportPreview(): Promise<ApiResult<ExportPreview>> {
  return parseResult(await requestJson(PREVIEW_PATH), parseExportPreview);
}

/**
 * 등록한 가릴 문구를 가져옵니다.
 * @returns {Promise<ApiResult<string[]>>} 문구 목록 또는 오류 코드
 */
export async function requestMaskedPhrases(): Promise<ApiResult<string[]>> {
  return parseResult(await requestJson(PHRASES_PATH), parseMaskedPhrases);
}

/**
 * 가릴 문구를 통째로 바꿉니다.
 * @param {readonly string[]} phrases - 새 문구들
 * @returns {Promise<ApiResult<string[]>>} 바뀐 문구 목록 또는 오류 코드
 */
export async function requestMaskedPhrasesSave(
  phrases: readonly string[],
): Promise<ApiResult<string[]>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ phrases }) };
  return parseResult(await requestJson(PHRASES_PATH, init), parseMaskedPhrases);
}
