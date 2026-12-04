/**
 * @file exportClient.ts
 * @description 브라우저가 웹 서버(BFF)의 학습 데이터 내보내기 API를 부릅니다.
 * @module features/feedback/services/exportClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseBundleBoard, parseExportBundle } from "@/features/feedback/lib/bundleParse";
import { parseExportPreview, parseMaskedPhrases } from "@/features/feedback/lib/exportParse";
import type { BundleBoard, ExportBundle, ExportPreview } from "@/features/feedback/types/export";

const BUNDLES_PATH = "/api/dataset-exports";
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

/**
 * 묶음 하나의 주소를 만듭니다.
 * @param {string} exportId - 묶음 번호
 * @returns {string} 웹 서버의 경로
 */
function bundlePath(exportId: string): string {
  return `${BUNDLES_PATH}/${encodeURIComponent(exportId)}`;
}

/**
 * 만든 묶음의 목록을 가져옵니다.
 * @returns {Promise<ApiResult<BundleBoard>>} 목록 또는 오류 코드
 */
export async function requestBundles(): Promise<ApiResult<BundleBoard>> {
  return parseResult(await requestJson(BUNDLES_PATH), parseBundleBoard);
}

/**
 * 새 묶음을 만들어 달라고 합니다. 파일은 뒤에서 만들어지므로, 답은 만드는 중인 묶음입니다.
 * @returns {Promise<ApiResult<ExportBundle>>} 만드는 중인 묶음 또는 오류 코드
 */
export async function requestBundleCreate(): Promise<ApiResult<ExportBundle>> {
  return parseResult(await requestJson(BUNDLES_PATH, { method: "POST" }), parseExportBundle);
}

/**
 * 만드는 중인 묶음을 멈춥니다.
 * @param {string} exportId - 묶음 번호
 * @returns {Promise<ApiResult<ExportBundle>>} 바뀐 묶음 또는 오류 코드
 */
export async function requestBundleCancel(exportId: string): Promise<ApiResult<ExportBundle>> {
  const result = await requestJson(`${bundlePath(exportId)}/cancel`, { method: "POST" });
  return parseResult(result, parseExportBundle);
}

/**
 * 묶음을 지웁니다.
 * @param {string} exportId - 묶음 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestBundleDelete(exportId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(bundlePath(exportId), { method: "DELETE" }));
}
