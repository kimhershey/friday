/**
 * @file jobServer.ts
 * @description 웹 서버 쪽에서 백엔드의 작업 API(IF-02)를 부릅니다.
 * @module features/jobs/services/jobServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const JOBS_PATH = "/jobs";

/**
 * 작업의 목록을 묻습니다.
 * @returns {Promise<BackendResult>} 작업과 끝나지 않은 작업의 수
 */
export function fetchJobs(): Promise<BackendResult> {
  return requestBackendJson("GET", JOBS_PATH);
}

/**
 * 작업 한 건과 그 진행 기록을 묻습니다.
 * @param {string} jobId - 확인된 작업 번호
 * @returns {Promise<BackendResult>} 작업과 진행 기록
 */
export function fetchJob(jobId: string): Promise<BackendResult> {
  return requestBackendJson("GET", `${JOBS_PATH}/${jobId}`);
}

/**
 * 작업의 취소를 요청합니다. 끝났는지는 백엔드가 다시 확인합니다.
 * @param {string} jobId - 확인된 작업 번호
 * @returns {Promise<BackendResult>} 요청한 뒤의 작업
 */
export function cancelJob(jobId: string): Promise<BackendResult> {
  return requestBackendJson("POST", `${JOBS_PATH}/${jobId}/cancel`);
}
