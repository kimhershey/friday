/**
 * @file modelsServer.ts
 * @description 웹 서버 쪽에서 백엔드의 모델 관리 API(IF-02)를 부릅니다.
 * @module features/models/services/modelsServer
 */

import "server-only";

import { isRecord } from "@/common/lib/apiError";
import { buildBackendUploadUrl, requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { ModelAction, OperatingMode } from "@/features/models/types/models";

const MODELS_PATH = "/models";
const UPLOAD_PATH_PREFIX = "/uploads/models/";

/** 화면의 동작 이름과 백엔드의 경로. */
const ACTION_PATHS: Readonly<Record<ModelAction, string>> = {
  "cancel-import": "import/cancel",
  archive: "archive",
  restore: "restore",
};

/**
 * 등록부의 모델을 모두 묻습니다.
 * @returns {Promise<BackendResult>} 모델 목록
 */
export function fetchModels(): Promise<BackendResult> {
  return requestBackendJson("GET", MODELS_PATH);
}

/**
 * 운영 모드의 자리 배정을 묻습니다.
 * @param {OperatingMode} mode - 확인된 운영 모드
 * @returns {Promise<BackendResult>} 자리 배정 묶음
 */
export function fetchSlotBoard(mode: OperatingMode): Promise<BackendResult> {
  return requestBackendJson("GET", `${MODELS_PATH}/slots/${mode}`);
}

/**
 * 고른 조합이 GPU 메모리 예산 안에 드는지 저장하지 않고 확인합니다.
 * @param {OperatingMode} mode - 확인된 운영 모드
 * @param {Record<string, unknown>} body - 자리 이름과 모델 번호
 * @returns {Promise<BackendResult>} 그 조합의 자리 배정 묶음
 */
export function checkSlotBoard(
  mode: OperatingMode,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("POST", `${MODELS_PATH}/slots/${mode}/check`, { body });
}

/**
 * 자리 배정을 저장합니다. 예산을 넘으면 백엔드가 거절합니다.
 * @param {OperatingMode} mode - 확인된 운영 모드
 * @param {Record<string, unknown>} body - 자리 이름과 모델 번호
 * @returns {Promise<BackendResult>} 저장된 자리 배정 묶음
 */
export function saveSlotBoard(
  mode: OperatingMode,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PUT", `${MODELS_PATH}/slots/${mode}`, { body });
}

/**
 * 모델에 동작(가져오기 취소, 보관, 되살리기)을 합니다.
 * @param {string} modelId - 확인된 모델 번호
 * @param {ModelAction} action - 확인된 동작
 * @returns {Promise<BackendResult>} 바뀐 모델
 */
export function runModelAction(modelId: string, action: ModelAction): Promise<BackendResult> {
  return requestBackendJson("POST", `${MODELS_PATH}/${modelId}/${ACTION_PATHS[action]}`);
}

/**
 * 모델을 등록부와 Data Storage에서 지웁니다.
 * @param {string} modelId - 확인된 모델 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function deleteModel(modelId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${MODELS_PATH}/${modelId}`);
}

/**
 * 이 PC의 파일을 올릴 수 있는 표를 받아 옵니다(IF-10). 브라우저에는 올릴 주소와 표만 넘기고,
 * 서비스 토큰은 넘기지 않습니다.
 * @param {Record<string, unknown>} body - 모델의 이름, 종류, 형식, 파일 이름과 크기
 * @returns {Promise<BackendResult>} 등록된 모델, 올릴 주소, 한 번 쓰는 표
 */
export async function openModelUpload(body: Record<string, unknown>): Promise<BackendResult> {
  const result = await requestBackendJson("POST", `${MODELS_PATH}/uploads`, { body });
  if (result.kind !== "ok") {
    return result;
  }

  // 백엔드가 알려 준 경로가 올리기 경로일 때만 주소로 바꿔 넘깁니다.
  const data = result.data;
  const uploadPath = isRecord(data) ? data.upload_path : null;
  const isUploadPath = typeof uploadPath === "string" && uploadPath.startsWith(UPLOAD_PATH_PREFIX);
  if (!isRecord(data) || !isUploadPath) {
    return { kind: "unreachable" };
  }
  return {
    kind: "ok",
    status: result.status,
    data: {
      model: data.model,
      upload_url: buildBackendUploadUrl(uploadPath),
      token: data.token,
      expires_at: data.expires_at,
    },
  };
}
