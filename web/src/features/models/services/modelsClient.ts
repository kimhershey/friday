/**
 * @file modelsClient.ts
 * @description 브라우저가 웹 서버(BFF)의 모델 API를 부르고, 받은 표로 모델 파일을 백엔드에 올립니다(IF-10).
 * @module features/models/services/modelsClient
 */

import { parseApiError } from "@/common/lib/apiError";
import {
  parseModelList,
  parseSlotBoard,
  parseUploadTicket,
} from "@/features/models/lib/modelsParse";
import type {
  ImportRequest,
  ModelAction,
  ModelItem,
  ModelsResult,
  OperatingMode,
  SlotAssignments,
  SlotBoard,
  UploadTicket,
} from "@/features/models/types/models";

const MODELS_API_PATH = "/api/models";
const JSON_HEADERS = { "Content-Type": "application/json" } as const;
const NO_CONTENT_STATUS = 204;
const PERCENT = 100;

/** 웹 서버에 닿지 못했거나 답의 모양이 다를 때의 오류 코드. */
export const REQUEST_FAILED_CODE = "request_failed";

/** 파일을 올리다 실패했을 때의 오류 코드. */
export const UPLOAD_FAILED_CODE = "upload_failed";

type Failure = Extract<ModelsResult<never>, { ok: false }>;

const REQUEST_FAILURE: Failure = { ok: false, code: REQUEST_FAILED_CODE };

/**
 * 오류 상태의 답에서 오류 코드와 딸린 값을 읽습니다.
 * @param {Response} response - 웹 서버의 오류 답
 * @returns {Promise<Failure>} 오류 코드. 읽지 못하면 일반 실패 코드
 */
async function readFailure(response: Response): Promise<Failure> {
  try {
    const error = parseApiError(await response.json());
    if (error === null) {
      return REQUEST_FAILURE;
    }
    return { ok: false, code: error.code, data: error.data };
  } catch {
    return REQUEST_FAILURE;
  }
}

/**
 * 웹 서버에 요청하고 JSON 답을 받습니다. 내용 없는 답(204)은 null로 돌려줍니다.
 * @param {string} path - API 경로
 * @param {RequestInit} [init] - 요청 설정
 * @returns {Promise<ModelsResult<unknown>>} 답의 JSON 또는 오류 코드
 */
async function requestJson(path: string, init: RequestInit = {}): Promise<ModelsResult<unknown>> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", ...init });
  } catch {
    return REQUEST_FAILURE;
  }
  if (!response.ok) {
    return readFailure(response);
  }
  if (response.status === NO_CONTENT_STATUS) {
    return { ok: true, value: null };
  }
  try {
    return { ok: true, value: await response.json() };
  } catch {
    return REQUEST_FAILURE;
  }
}

/**
 * 답을 정해진 모양으로 읽습니다. 모양이 다르면 실패로 알립니다.
 * @param {ModelsResult<unknown>} result - 웹 서버를 부른 결과
 * @param {(data: unknown) => T | null} parse - 모양을 확인해 읽는 함수
 * @returns {ModelsResult<T>} 읽은 값 또는 오류 코드
 */
function parseResult<T>(
  result: ModelsResult<unknown>,
  parse: (data: unknown) => T | null,
): ModelsResult<T> {
  if (!result.ok) {
    return result;
  }
  const value = parse(result.value);
  if (value === null) {
    return REQUEST_FAILURE;
  }
  return { ok: true, value };
}

/**
 * 등록부의 모델을 가져옵니다.
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ModelsResult<ModelItem[]>>} 모델 목록
 */
export async function requestModels(signal?: AbortSignal): Promise<ModelsResult<ModelItem[]>> {
  return parseResult(await requestJson(MODELS_API_PATH, { signal }), parseModelList);
}

/**
 * 운영 모드의 자리 배정을 가져옵니다.
 * @param {OperatingMode} mode - 운영 모드
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<ModelsResult<SlotBoard>>} 자리 배정 묶음
 */
export async function requestSlotBoard(
  mode: OperatingMode,
  signal?: AbortSignal,
): Promise<ModelsResult<SlotBoard>> {
  return parseResult(await requestJson(`${MODELS_API_PATH}/slots/${mode}`, { signal }), parseSlotBoard);
}

/**
 * 고른 조합의 GPU 메모리를 저장하지 않고 셈합니다.
 * @param {OperatingMode} mode - 운영 모드
 * @param {SlotAssignments} assignments - 자리 이름과 모델 번호
 * @returns {Promise<ModelsResult<SlotBoard>>} 그 조합의 자리 배정 묶음
 */
export async function requestSlotCheck(
  mode: OperatingMode,
  assignments: SlotAssignments,
): Promise<ModelsResult<SlotBoard>> {
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ assignments }) };
  return parseResult(await requestJson(`${MODELS_API_PATH}/slots/${mode}/check`, init), parseSlotBoard);
}

/**
 * 자리 배정을 저장합니다.
 * @param {OperatingMode} mode - 운영 모드
 * @param {SlotAssignments} assignments - 자리 이름과 모델 번호
 * @returns {Promise<ModelsResult<SlotBoard>>} 저장된 자리 배정 묶음. 예산을 넘으면 오류 코드와 넘는 양
 */
export async function requestSlotSave(
  mode: OperatingMode,
  assignments: SlotAssignments,
): Promise<ModelsResult<SlotBoard>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ assignments }) };
  return parseResult(await requestJson(`${MODELS_API_PATH}/slots/${mode}`, init), parseSlotBoard);
}

/**
 * 모델에 동작(가져오기 취소, 보관, 되살리기)을 합니다.
 * @param {string} modelId - 모델 번호
 * @param {ModelAction} action - 동작
 * @returns {Promise<ModelsResult<null>>} 성공 또는 오류 코드
 */
export async function requestModelAction(
  modelId: string,
  action: ModelAction,
): Promise<ModelsResult<null>> {
  const path = `${MODELS_API_PATH}/${encodeURIComponent(modelId)}/${action}`;
  const result = await requestJson(path, { method: "POST" });
  return result.ok ? { ok: true, value: null } : result;
}

/**
 * 모델을 지웁니다.
 * @param {string} modelId - 모델 번호
 * @returns {Promise<ModelsResult<null>>} 성공 또는 오류 코드
 */
export async function requestModelDelete(modelId: string): Promise<ModelsResult<null>> {
  const path = `${MODELS_API_PATH}/${encodeURIComponent(modelId)}`;
  const result = await requestJson(path, { method: "DELETE" });
  return result.ok ? { ok: true, value: null } : result;
}

/**
 * 가져올 모델을 등록하고 파일을 올릴 표를 받습니다.
 * @param {ImportRequest} request - 모델의 이름, 종류, 형식, 파일
 * @returns {Promise<ModelsResult<UploadTicket>>} 올리기 표
 */
export async function requestUploadTicket(
  request: ImportRequest,
): Promise<ModelsResult<UploadTicket>> {
  const body: Record<string, unknown> = {
    name: request.name,
    kind: request.kind,
    model_format: request.modelFormat,
    file_name: request.file.name,
    size_bytes: request.file.size,
    external_training: request.kind === "adapter",
  };
  if (request.licenseName !== null) {
    body.license_name = request.licenseName;
  }
  const init = { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) };
  return parseResult(await requestJson(`${MODELS_API_PATH}/uploads`, init), parseUploadTicket);
}

/**
 * 받은 표로 모델 파일을 백엔드에 올립니다. 큰 파일이므로 올린 양을 알립니다.
 * @param {UploadTicket} ticket - 올리기 표
 * @param {File} file - 올릴 파일
 * @param {(percent: number) => void} onProgress - 올린 양(0~100)을 받는 함수
 * @param {AbortSignal} signal - 취소를 누르면 켜지는 신호
 * @returns {Promise<ModelsResult<null>>} 성공 또는 오류 코드
 */
export function uploadModelFile(
  ticket: UploadTicket,
  file: File,
  onProgress: (percent: number) => void,
  signal: AbortSignal,
): Promise<ModelsResult<null>> {
  return new Promise((resolve) => {
    // 올린 양을 알려면 fetch 대신 XMLHttpRequest를 씁니다.
    const request = new XMLHttpRequest();
    const fail = (): void => resolve({ ok: false, code: UPLOAD_FAILED_CODE });

    request.open("PUT", ticket.uploadUrl);
    request.setRequestHeader("Authorization", `Bearer ${ticket.token}`);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.round((event.loaded / event.total) * PERCENT));
      }
    };
    request.onerror = fail;
    request.onabort = fail;
    request.onload = () => {
      const isSuccess = request.status >= 200 && request.status < 300;
      if (isSuccess) {
        resolve({ ok: true, value: null });
        return;
      }
      // 백엔드의 오류 코드를 읽을 수 있으면 그것으로 알립니다.
      try {
        const error = parseApiError(JSON.parse(request.responseText));
        resolve({ ok: false, code: error?.code ?? UPLOAD_FAILED_CODE });
      } catch {
        fail();
      }
    };

    signal.addEventListener("abort", () => request.abort(), { once: true });
    request.send(file);
  });
}
