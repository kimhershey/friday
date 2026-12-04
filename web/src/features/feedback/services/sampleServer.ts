/**
 * @file sampleServer.ts
 * @description 웹 서버 쪽에서 백엔드의 학습 표본 API와 피드백 설정 API(IF-02)를 부릅니다.
 * @module features/feedback/services/sampleServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

/**
 * 고른 상태의 학습 표본과 상태마다의 수를 묻습니다.
 * @param {string} query - 확인된 질의("status=…&limit=…")
 * @returns {Promise<BackendResult>} 표본 목록과 수
 */
export function fetchTrainingSamples(query: string): Promise<BackendResult> {
  return requestBackendJson("GET", `/training-samples?${query}`);
}

/**
 * 검토 화면의 결정을 표본에 남깁니다.
 * @param {string} sampleId - 확인된 표본의 번호
 * @param {Record<string, unknown>} body - 옮길 상태와, 있으면 고친 답
 * @returns {Promise<BackendResult>} 바뀐 표본
 */
export function decideTrainingSample(
  sampleId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PATCH", `/training-samples/${sampleId}`, { body });
}

/**
 * 피드백을 모으는 중인지 묻습니다.
 * @returns {Promise<BackendResult>} 피드백 설정
 */
export function fetchFeedbackSettings(): Promise<BackendResult> {
  return requestBackendJson("GET", "/feedback/settings");
}

/**
 * 피드백 설정(모을지, 민감한 도구의 결과를 뺄지)을 바꿉니다. 적지 않은 값은 그대로 둡니다.
 * @param {Record<string, unknown>} body - 바꿀 값
 * @returns {Promise<BackendResult>} 바뀐 피드백 설정
 */
export function saveFeedbackSettings(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("PUT", "/feedback/settings", { body });
}
