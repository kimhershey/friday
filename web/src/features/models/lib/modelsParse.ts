/**
 * @file modelsParse.ts
 * @description 웹 서버가 준 모델 등록부, 자리 배정, 올리기 표의 모양을 확인해 읽습니다.
 * @module features/models/lib/modelsParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MODEL_FORMATS,
  MODEL_KINDS,
  MODEL_STATUSES,
  type ImportProgress,
  type ModelFormat,
  type ModelItem,
  type ModelKind,
  type ModelStatus,
  type SlotBoard,
  type SlotRow,
  type UploadTicket,
} from "@/features/models/types/models";

/**
 * 값이 정해진 낱말 가운데 하나인지 확인합니다.
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 목록에 있으면 true
 */
function isOneOf<T extends string>(allowed: readonly T[], value: unknown): value is T {
  return allowed.some((item) => item === value);
}

/**
 * 가져오기 진행을 읽습니다.
 * @param {unknown} data - 응답의 import_progress 항목
 * @returns {ImportProgress | null} 읽은 진행. 없거나 모양이 다르면 null
 */
function parseImportProgress(data: unknown): ImportProgress | null {
  if (!isRecord(data)) {
    return null;
  }
  const { step_number: stepNumber, step_count: stepCount } = data;
  if (typeof stepNumber !== "number" || typeof stepCount !== "number") {
    return null;
  }
  return { stepNumber, stepCount, cancelRequested: data.cancel_requested === true };
}

/**
 * 등록부의 모델 하나를 읽습니다.
 * @param {unknown} data - 모델의 JSON
 * @returns {ModelItem | null} 읽은 모델. 모양이 다르면 null
 */
export function parseModel(data: unknown): ModelItem | null {
  if (!isRecord(data) || typeof data.id !== "string" || typeof data.name !== "string") {
    return null;
  }
  const kind: unknown = data.kind;
  const modelFormat: unknown = data.model_format;
  const status: unknown = data.status;
  const hasKnownWords =
    isOneOf<ModelKind>(MODEL_KINDS, kind) &&
    isOneOf<ModelFormat>(MODEL_FORMATS, modelFormat) &&
    isOneOf<ModelStatus>(MODEL_STATUSES, status);
  if (!hasKnownWords) {
    return null;
  }
  return {
    id: data.id,
    name: data.name,
    kind,
    modelFormat,
    status,
    quantization: typeof data.quantization === "string" ? data.quantization : null,
    sizeBytes: typeof data.size_bytes === "number" ? data.size_bytes : null,
    statusDetail: typeof data.status_detail === "string" ? data.status_detail : null,
    importProgress: parseImportProgress(data.import_progress),
    isInUse: Array.isArray(data.in_use) && data.in_use.length > 0,
    baseModelId: typeof data.base_model_id === "string" ? data.base_model_id : null,
  };
}

/**
 * 모델 목록 응답을 읽습니다.
 * @param {unknown} data - 응답의 JSON
 * @returns {ModelItem[] | null} 모델 목록. 모양이 다르면 null
 */
export function parseModelList(data: unknown): ModelItem[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const models: ModelItem[] = [];
  for (const item of data.items) {
    const model = parseModel(item);
    if (model === null) {
      return null;
    }
    models.push(model);
  }
  return models;
}

/**
 * 자리 하나를 읽습니다.
 * @param {unknown} data - 자리의 JSON
 * @returns {SlotRow | null} 읽은 자리. 모양이 다르면 null
 */
function parseSlot(data: unknown): SlotRow | null {
  if (!isRecord(data) || typeof data.name !== "string" || !Array.isArray(data.kinds)) {
    return null;
  }
  const kinds = data.kinds.filter((kind): kind is ModelKind => isOneOf<ModelKind>(MODEL_KINDS, kind));
  if (typeof data.memory_mb !== "number") {
    return null;
  }
  return {
    name: data.name,
    kinds,
    usesGpu: data.uses_gpu === true,
    sharesWith: typeof data.shares_with === "string" ? data.shares_with : null,
    modelId: typeof data.model_id === "string" ? data.model_id : null,
    memoryMb: data.memory_mb,
  };
}

/**
 * 자리 배정 묶음 응답을 읽습니다.
 * @param {unknown} data - 응답의 JSON
 * @returns {SlotBoard | null} 자리 배정 묶음. 모양이 다르면 null
 */
export function parseSlotBoard(data: unknown): SlotBoard | null {
  if (!isRecord(data) || !Array.isArray(data.slots)) {
    return null;
  }
  const numbers = [data.total_mb, data.budget_mb, data.used_mb, data.remaining_mb, data.over_mb];
  if (!numbers.every((value) => typeof value === "number")) {
    return null;
  }
  const slots: SlotRow[] = [];
  for (const item of data.slots) {
    const slot = parseSlot(item);
    if (slot === null) {
      return null;
    }
    slots.push(slot);
  }
  return {
    totalMb: data.total_mb as number,
    budgetMb: data.budget_mb as number,
    usedMb: data.used_mb as number,
    remainingMb: data.remaining_mb as number,
    overMb: data.over_mb as number,
    isWithinBudget: data.within_budget === true,
    slots,
  };
}

/**
 * 올리기 표 응답을 읽습니다.
 * @param {unknown} data - 응답의 JSON
 * @returns {UploadTicket | null} 올리기 표. 모양이 다르면 null
 */
export function parseUploadTicket(data: unknown): UploadTicket | null {
  if (!isRecord(data) || !isRecord(data.model)) {
    return null;
  }
  const modelId = data.model.id;
  const { upload_url: uploadUrl, token } = data;
  if (typeof modelId !== "string" || typeof uploadUrl !== "string" || typeof token !== "string") {
    return null;
  }
  return { modelId, uploadUrl, token };
}
