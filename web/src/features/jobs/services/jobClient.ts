/**
 * @file jobClient.ts
 * @description 브라우저가 웹 서버(BFF)의 작업 API를 부릅니다.
 * @module features/jobs/services/jobClient
 */

import { parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseJob, parseJobBoard, parseJobDetail } from "@/features/jobs/lib/jobParse";
import type { Job, JobBoard, JobDetail } from "@/features/jobs/types/job";

const JOBS_API_PATH = "/api/jobs";

/**
 * 작업의 목록을 가져옵니다.
 * @returns {Promise<ApiResult<JobBoard>>} 작업의 목록 또는 오류 코드
 */
export async function requestJobs(): Promise<ApiResult<JobBoard>> {
  return parseResult(await requestJson(JOBS_API_PATH), parseJobBoard);
}

/**
 * 작업 한 건과 그 진행 기록을 가져옵니다.
 * @param {string} jobId - 작업 번호
 * @returns {Promise<ApiResult<JobDetail>>} 작업과 진행 기록 또는 오류 코드
 */
export async function requestJob(jobId: string): Promise<ApiResult<JobDetail>> {
  const path = `${JOBS_API_PATH}/${encodeURIComponent(jobId)}`;
  return parseResult(await requestJson(path), parseJobDetail);
}

/**
 * 작업의 취소를 요청합니다.
 * @param {string} jobId - 작업 번호
 * @returns {Promise<ApiResult<Job>>} 요청한 뒤의 작업 또는 오류 코드
 */
export async function requestCancelJob(jobId: string): Promise<ApiResult<Job>> {
  const path = `${JOBS_API_PATH}/${encodeURIComponent(jobId)}/cancel`;
  return parseResult(await requestJson(path, { method: "POST" }), parseJob);
}
