/**
 * @file evalsParse.ts
 * @description 웹 서버가 준 평가, 교체 판정, 되돌리기의 모양을 확인해 읽습니다.
 * @module features/models/lib/evalsParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  EVAL_RUN_STATUSES,
  REPLACE_BLOCKERS,
  type EvalBoard,
  type EvalCriteria,
  type EvalModel,
  type EvalRun,
  type EvalRunStatus,
  type ReplaceBlocker,
  type ReplaceVerdict,
  type RollbackTarget,
  type SetChange,
} from "@/features/models/types/evals";

/**
 * 값이 글자면 그대로, 아니면 null을 줍니다.
 * @param {unknown} value - 확인할 값
 * @returns {string | null} 글자 또는 null
 */
function textOrNull(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/**
 * 값이 수면 그대로, 아니면 null을 줍니다.
 * @param {unknown} value - 확인할 값
 * @returns {number | null} 수 또는 null
 */
function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

/**
 * 모델의 가장 나중 평가를 읽습니다.
 * @param {unknown} data - 응답의 run 항목
 * @returns {EvalRun | null} 읽은 평가. 없거나 모양이 다르면 null
 */
function parseRun(data: unknown): EvalRun | null {
  if (!isRecord(data) || typeof data.id !== "string") {
    return null;
  }
  const status = EVAL_RUN_STATUSES.find((item): item is EvalRunStatus => item === data.status);
  if (status === undefined) {
    return null;
  }
  return {
    id: data.id,
    status,
    score: numberOrNull(data.score),
    step: textOrNull(data.step),
    progress: numberOrNull(data.progress),
    cancelRequested: data.cancel_requested === true,
    errorCode: textOrNull(data.error_code),
  };
}

/**
 * 가장 많이 내린 세트를 읽습니다.
 * @param {unknown} data - 응답의 worst_set 항목
 * @returns {SetChange | null} 읽은 값. 없거나 모양이 다르면 null
 */
function parseSetChange(data: unknown): SetChange | null {
  if (!isRecord(data) || typeof data.set_id !== "string" || typeof data.delta !== "number") {
    return null;
  }
  return { setId: data.set_id, delta: data.delta };
}

/**
 * 교체 판정을 읽습니다.
 * @param {unknown} data - 응답의 verdict 항목
 * @returns {ReplaceVerdict | null} 읽은 판정. 없거나 모양이 다르면 null
 */
function parseVerdict(data: unknown): ReplaceVerdict | null {
  if (!isRecord(data) || typeof data.recommended !== "boolean") {
    return null;
  }
  const { before, after, gain } = data;
  if (typeof before !== "number" || typeof after !== "number" || typeof gain !== "number") {
    return null;
  }
  const rawBlockers: unknown[] = Array.isArray(data.blockers) ? data.blockers : [];
  const blockers = REPLACE_BLOCKERS.filter((item): item is ReplaceBlocker => rawBlockers.includes(item));
  return {
    recommended: data.recommended,
    before,
    after,
    gain,
    worstSet: parseSetChange(data.worst_set),
    blockers,
  };
}

/**
 * 평가의 대상이 되는 모델 하나를 읽습니다.
 * @param {unknown} data - 모델의 JSON
 * @returns {EvalModel | null} 읽은 모델. 모양이 다르면 null
 */
function parseEvalModel(data: unknown): EvalModel | null {
  if (!isRecord(data) || typeof data.model_id !== "string" || typeof data.name !== "string") {
    return null;
  }
  return {
    modelId: data.model_id,
    name: data.name,
    datasetVersion: textOrNull(data.dataset_version),
    baseModel: textOrNull(data.base_model),
    tokensPerSecond: numberOrNull(data.tokens_per_second),
    run: parseRun(data.run),
    verdict: parseVerdict(data.verdict),
  };
}

/**
 * 되돌리기의 대상을 읽습니다.
 * @param {unknown} data - 응답의 rollback 항목
 * @returns {RollbackTarget} 읽은 값. 모양이 다르면 되돌릴 수 없는 것으로 봅니다.
 */
function parseRollback(data: unknown): RollbackTarget {
  if (!isRecord(data)) {
    return { available: false, modelName: null };
  }
  return { available: data.available === true, modelName: textOrNull(data.model_name) };
}

/**
 * 교체를 제안하는 기준을 읽습니다.
 * @param {unknown} data - 응답의 criteria 항목
 * @returns {EvalCriteria | null} 읽은 기준. 모양이 다르면 null
 */
function parseCriteria(data: unknown): EvalCriteria | null {
  if (!isRecord(data)) {
    return null;
  }
  const { min_gain: minGain, max_set_drop: maxSetDrop, min_tokens_per_second: minSpeed } = data;
  if (typeof minGain !== "number" || typeof maxSetDrop !== "number" || typeof minSpeed !== "number") {
    return null;
  }
  return { minGain, maxSetDrop, minTokensPerSecond: minSpeed };
}

/**
 * "학습 결과물" 탭의 전체 값을 읽습니다.
 * @param {unknown} data - 응답의 JSON
 * @returns {EvalBoard | null} 읽은 값. 모양이 다르면 null
 */
export function parseEvalBoard(data: unknown): EvalBoard | null {
  if (!isRecord(data) || !Array.isArray(data.candidates)) {
    return null;
  }
  const criteria = parseCriteria(data.criteria);
  if (criteria === null) {
    return null;
  }
  const rawCandidates: unknown[] = data.candidates;
  const candidates = rawCandidates.map(parseEvalModel).filter((item): item is EvalModel => item !== null);
  return {
    baseline: parseEvalModel(data.baseline),
    candidates,
    rollback: parseRollback(data.rollback),
    criteria,
    isRunning: data.is_running === true,
  };
}

/**
 * 묶음의 목록에서 다 만든 묶음의 버전만 읽습니다. 가져오기 양식의 "학습에 쓴 묶음"에 씁니다.
 * @param {unknown} data - 묶음 목록의 JSON
 * @returns {number[] | null} 버전(새것부터). 모양이 다르면 null
 */
export function parseBundleVersions(data: unknown): number[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const items: unknown[] = data.items;
  const versions: number[] = [];
  for (const item of items) {
    if (isRecord(item) && item.status === "ready" && typeof item.version === "number") {
      versions.push(item.version);
    }
  }
  return versions.sort((left, right) => right - left);
}
