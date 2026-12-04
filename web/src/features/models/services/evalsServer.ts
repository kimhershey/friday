/**
 * @file evalsServer.ts
 * @description 웹 서버 쪽에서 백엔드의 평가, 교체, 되돌리기 API(IF-02)를 부릅니다.
 * @module features/models/services/evalsServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { EvalAction } from "@/features/models/types/evals";

const MODELS_PATH = "/models";

/** 화면의 동작 이름과 백엔드의 경로. */
const ACTION_PATHS: Readonly<Record<EvalAction, string>> = {
  start: "evals",
  cancel: "evals/cancel",
  replace: "replace",
};

/**
 * 지금 모델, 학습 결과물, 그 평가와 판정을 묻습니다.
 * @returns {Promise<BackendResult>} "학습 결과물" 탭의 전체 값
 */
export function fetchEvalBoard(): Promise<BackendResult> {
  return requestBackendJson("GET", `${MODELS_PATH}/evals`);
}

/**
 * 학습 결과물에 동작(평가 시작, 평가 멈춤, 교체)을 합니다. 교체 조건은 백엔드가 다시 확인합니다.
 * @param {string} modelId - 확인된 모델 번호
 * @param {EvalAction} action - 확인된 동작
 * @returns {Promise<BackendResult>} 바뀐 뒤의 전체 값
 */
export function runEvalAction(modelId: string, action: EvalAction): Promise<BackendResult> {
  return requestBackendJson("POST", `${MODELS_PATH}/${modelId}/${ACTION_PATHS[action]}`);
}

/**
 * 대화 모델을 가장 나중에 바꾸기 전의 것으로 되돌립니다.
 * @returns {Promise<BackendResult>} 바뀐 뒤의 전체 값
 */
export function rollbackChatModel(): Promise<BackendResult> {
  return requestBackendJson("POST", `${MODELS_PATH}/evals/rollback`);
}
