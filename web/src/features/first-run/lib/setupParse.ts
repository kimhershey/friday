/**
 * @file setupParse.ts
 * @description 백엔드가 준 첫 설정의 상태를 읽습니다. 모양이 다르면 받지 않습니다.
 * @module features/first-run/lib/setupParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  CHECK_STATES,
  SPEECH_MODEL_STATES,
  type ChatModel,
  type CheckState,
  type OsCheck,
  type PcChecks,
  type SetupModels,
  type SetupStatus,
  type SpeechModel,
  type SpeechModelState,
} from "@/features/first-run/types/setup";
import { MODEL_STATUSES, type ModelStatus } from "@/features/models/types/models";

/**
 * 값이 점검 결과의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isCheckState(value: unknown): value is CheckState {
  return CHECK_STATES.some((state) => state === value);
}

/**
 * 값이 음성 모델의 상태의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isSpeechModelState(value: unknown): value is SpeechModelState {
  return SPEECH_MODEL_STATES.some((state) => state === value);
}

/**
 * 값이 모델의 상태의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isModelStatus(value: unknown): value is ModelStatus {
  return MODEL_STATUSES.some((status) => status === value);
}

/**
 * 값이 글이거나 null인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 글이거나 null이면 true
 */
function isTextOrNull(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

/**
 * 값이 수이거나 null인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 수이거나 null이면 true
 */
function isNumberOrNull(value: unknown): value is number | null {
  return value === null || typeof value === "number";
}

/**
 * 운영체제의 점검을 읽습니다.
 * @param {unknown} data - 점검의 JSON
 * @returns {OsCheck | null} 읽은 점검. 모양이 다르면 null
 */
function parseOsCheck(data: unknown): OsCheck | null {
  if (!isRecord(data)) {
    return null;
  }
  const { state, platform, version } = data;
  if (!isCheckState(state) || !isTextOrNull(platform) || !isTextOrNull(version)) {
    return null;
  }
  return { state, platform, version };
}

/**
 * 이 PC의 점검을 읽습니다.
 * @param {unknown} data - 점검의 JSON
 * @returns {PcChecks | null} 읽은 점검. 모양이 다르면 null
 */
function parsePcChecks(data: unknown): PcChecks | null {
  if (!isRecord(data) || !isRecord(data.gpu) || !isRecord(data.disk)) {
    return null;
  }
  const os = parseOsCheck(data.os);
  const gpuTotalMb = data.gpu.total_mb;
  const gpuBudgetMb = data.gpu.budget_mb;
  const diskFreeBytes = data.disk.free_bytes;
  if (os === null || !isCheckState(data.chrome)) {
    return null;
  }
  if (!isNumberOrNull(gpuTotalMb) || typeof gpuBudgetMb !== "number") {
    return null;
  }
  if (!isNumberOrNull(diskFreeBytes)) {
    return null;
  }
  return { os, gpuTotalMb, gpuBudgetMb, diskFreeBytes, chrome: data.chrome };
}

/**
 * 대화 자리의 모델을 읽습니다.
 * @param {unknown} data - 모델의 JSON
 * @returns {ChatModel | null} 읽은 모델. 모양이 다르면 null
 */
function parseChatModel(data: unknown): ChatModel | null {
  if (!isRecord(data)) {
    return null;
  }
  const { name, quantization, status } = data;
  const sizeBytes = data.size_bytes;
  if (typeof name !== "string" || !isTextOrNull(quantization)) {
    return null;
  }
  if (!isNumberOrNull(sizeBytes) || !isModelStatus(status)) {
    return null;
  }
  return { name, quantization, sizeBytes, status };
}

/**
 * 음성 모델 하나를 읽습니다.
 * @param {unknown} data - 모델의 JSON
 * @returns {SpeechModel | null} 읽은 모델. 모양이 다르면 null
 */
function parseSpeechModel(data: unknown): SpeechModel | null {
  if (!isRecord(data)) {
    return null;
  }
  const { name, state } = data;
  if (typeof name !== "string" || !isSpeechModelState(state)) {
    return null;
  }
  return { name, state };
}

/**
 * 모델들을 읽습니다.
 * @param {unknown} data - 모델들의 JSON
 * @returns {SetupModels | null} 읽은 모델들. 모양이 다르면 null
 */
function parseSetupModels(data: unknown): SetupModels | null {
  if (!isRecord(data)) {
    return null;
  }
  const stt = parseSpeechModel(data.stt);
  const tts = parseSpeechModel(data.tts);
  const usedMb = data.used_mb;
  const budgetMb = data.budget_mb;
  if (stt === null || tts === null || typeof usedMb !== "number" || typeof budgetMb !== "number") {
    return null;
  }

  // 대화 자리가 비어 있으면 null로 옵니다. 값이 있는데 모양이 다르면 받지 않습니다.
  if (data.chat === null) {
    return { chat: null, stt, tts, usedMb, budgetMb };
  }
  const chat = parseChatModel(data.chat);
  if (chat === null) {
    return null;
  }
  return { chat, stt, tts, usedMb, budgetMb };
}

/**
 * 백엔드가 준 첫 설정의 상태를 읽습니다.
 * @param {unknown} data - 상태의 JSON
 * @returns {SetupStatus | null} 읽은 상태. 모양이 다르면 null
 */
export function parseSetupStatus(data: unknown): SetupStatus | null {
  if (!isRecord(data)) {
    return null;
  }
  const completedAt = data.completed_at;
  const pc = parsePcChecks(data.pc);
  const models = parseSetupModels(data.models);
  if (!isTextOrNull(completedAt) || pc === null || models === null) {
    return null;
  }
  return { completedAt, pc, models };
}

/**
 * 백엔드가 준, 첫 설정을 마쳤는지의 답을 읽습니다.
 * @param {unknown} data - 답의 JSON
 * @returns {{ completedAt: string | null } | null} 마친 시각(아직이면 null). 모양이 다르면 null
 */
export function parseSetupCompletion(data: unknown): { completedAt: string | null } | null {
  if (!isRecord(data)) {
    return null;
  }
  const completedAt = data.completed_at;
  if (!isTextOrNull(completedAt)) {
    return null;
  }
  return { completedAt };
}
