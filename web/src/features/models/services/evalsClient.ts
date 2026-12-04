/**
 * @file evalsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 평가, 교체, 되돌리기 API를 부릅니다.
 * @module features/models/services/evalsClient
 */

import { parseResult, requestJson } from "@/common/services/bffClient";
import { parseBundleVersions, parseEvalBoard } from "@/features/models/lib/evalsParse";
import type { EvalAction, EvalBoard } from "@/features/models/types/evals";
import type { ModelsResult } from "@/features/models/types/models";

const EVALS_API_PATH = "/api/models/evals";
const MODELS_API_PATH = "/api/models";
const BUNDLES_API_PATH = "/api/dataset-exports";

/**
 * 지금 모델, 학습 결과물, 그 평가와 판정을 가져옵니다.
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ModelsResult<EvalBoard>>} 탭의 전체 값 또는 오류 코드
 */
export async function requestEvalBoard(signal?: AbortSignal): Promise<ModelsResult<EvalBoard>> {
  return parseResult(await requestJson(EVALS_API_PATH, { signal }), parseEvalBoard);
}

/**
 * 학습 결과물에 동작(평가 시작, 평가 멈춤, 교체)을 합니다.
 * @param {string} modelId - 모델 번호
 * @param {EvalAction} action - 동작
 * @returns {Promise<ModelsResult<EvalBoard>>} 바뀐 뒤의 전체 값 또는 오류 코드
 */
export async function requestEvalAction(
  modelId: string,
  action: EvalAction,
): Promise<ModelsResult<EvalBoard>> {
  const path = `${MODELS_API_PATH}/${encodeURIComponent(modelId)}/evals/${action}`;
  return parseResult(await requestJson(path, { method: "POST" }), parseEvalBoard);
}

/**
 * 대화 모델을 가장 나중에 바꾸기 전의 것으로 되돌립니다.
 * @returns {Promise<ModelsResult<EvalBoard>>} 바뀐 뒤의 전체 값 또는 오류 코드
 */
export async function requestRollback(): Promise<ModelsResult<EvalBoard>> {
  return parseResult(await requestJson(`${EVALS_API_PATH}/rollback`, { method: "POST" }), parseEvalBoard);
}

/**
 * 다 만든 학습 데이터 묶음의 버전을 가져옵니다. 가져오기 양식의 "학습에 쓴 묶음"에 씁니다.
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ModelsResult<number[]>>} 버전(새것부터) 또는 오류 코드
 */
export async function requestBundleVersions(signal?: AbortSignal): Promise<ModelsResult<number[]>> {
  return parseResult(await requestJson(BUNDLES_API_PATH, { signal }), parseBundleVersions);
}
