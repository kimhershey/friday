/**
 * @file exportServer.ts
 * @description 웹 서버 쪽에서 백엔드의 학습 데이터 내보내기 API(IF-02)를 부릅니다.
 * @module features/feedback/services/exportServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

/** 표본이 많으면 검사가 길어질 수 있어 넉넉히 기다립니다(ms). */
const PREVIEW_TIMEOUT_MS = 30000;
/** 입력 기록의 파일이 많으면 지우는 데 시간이 걸려 넉넉히 기다립니다(ms). */
const CLEAR_TIMEOUT_MS = 60000;

/**
 * 확정한 표본에서 가릴 곳을 찾은 미리 보기를 묻습니다.
 * @returns {Promise<BackendResult>} 미리 보기
 */
export function fetchExportPreview(): Promise<BackendResult> {
  return requestBackendJson("GET", "/dataset-exports/preview", { timeoutMs: PREVIEW_TIMEOUT_MS });
}

/**
 * 사용자가 등록한 가릴 문구를 묻습니다.
 * @returns {Promise<BackendResult>} 문구 목록
 */
export function fetchMaskedPhrases(): Promise<BackendResult> {
  return requestBackendJson("GET", "/dataset-exports/masked-phrases");
}

/**
 * 가릴 문구를 통째로 바꿉니다.
 * @param {Record<string, unknown>} body - 새 문구들
 * @returns {Promise<BackendResult>} 바뀐 문구 목록
 */
export function saveMaskedPhrases(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", "/dataset-exports/masked-phrases", { body });
}

/**
 * 만든 묶음의 목록과 다음에 만들 버전을 묻습니다.
 * @returns {Promise<BackendResult>} 묶음의 목록
 */
export function fetchDatasetExports(): Promise<BackendResult> {
  return requestBackendJson("GET", "/dataset-exports");
}

/**
 * 새 묶음을 만드는 작업을 등록합니다. 파일은 작업 실행기가 만듭니다.
 * @returns {Promise<BackendResult>} 만드는 중인 묶음
 */
export function createDatasetExport(): Promise<BackendResult> {
  return requestBackendJson("POST", "/dataset-exports");
}

/**
 * 만드는 중인 묶음을 멈춥니다.
 * @param {string} exportId - 묶음 번호(UUID로 확인된 값)
 * @returns {Promise<BackendResult>} 바뀐 묶음
 */
export function cancelDatasetExport(exportId: string): Promise<BackendResult> {
  return requestBackendJson("POST", `/dataset-exports/${exportId}/cancel`);
}

/**
 * 묶음의 파일을 지우고 목록에서 뺍니다.
 * @param {string} exportId - 묶음 번호(UUID로 확인된 값)
 * @returns {Promise<BackendResult>} 지운 결과
 */
export function deleteDatasetExport(exportId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `/dataset-exports/${exportId}`);
}

/**
 * 모은 기록(표본, 평가와 고친 답, 입력 기록)을 모두 지웁니다. 만든 묶음은 남습니다.
 * @returns {Promise<BackendResult>} 지운 수
 */
export function clearCollectedRecords(): Promise<BackendResult> {
  return requestBackendJson("DELETE", "/feedback/collected", { timeoutMs: CLEAR_TIMEOUT_MS });
}
