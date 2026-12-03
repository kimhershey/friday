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
