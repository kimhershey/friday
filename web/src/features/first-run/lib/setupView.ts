/**
 * @file setupView.ts
 * @description 첫 설정의 상태를 화면에 적을 값으로 바꿉니다: 크기 적기, 준비된 모델 세기, 줄의 색 고르기.
 * @module features/first-run/lib/setupView
 */

import type { CheckState, SetupModels, SpeechModelState } from "@/features/first-run/types/setup";
import type { ModelStatus } from "@/features/models/types/models";

const MB_PER_GB = 1024;
const BYTES_PER_GB = 1024 * 1024 * 1024;

/** 줄의 값에 입히는 색: 맞음, 살펴볼 것, 흐리게, 그대로. */
export type RowTone = "ok" | "warn" | "muted" | "plain";

/** 첫 설정이 세는 모델의 수: 주 대화, 음성 인식, 음성 합성. */
export const SETUP_MODEL_COUNT = 3;

/**
 * GB 값을 적습니다. 소수 한 자리까지 적되, 딱 떨어지면 소수를 적지 않습니다.
 * @param {number} gigabytes - GB 값
 * @returns {string} "32", "22.1" 같은 값(단위 없음)
 */
function trimGigabytes(gigabytes: number): string {
  const text = gigabytes.toFixed(1);
  if (text.endsWith(".0")) {
    return text.slice(0, -2);
  }
  return text;
}

/**
 * MB 값을 GB로 적습니다.
 * @param {number} megabytes - MB 값
 * @returns {string} "32", "22.1" 같은 GB 값(단위 없음)
 */
export function formatGigabytesFromMb(megabytes: number): string {
  return trimGigabytes(megabytes / MB_PER_GB);
}

/**
 * 바이트 값을 GB로 적습니다.
 * @param {number} bytes - 바이트 값
 * @returns {string} "412", "0.5" 같은 GB 값(단위 없음)
 */
export function formatGigabytesFromBytes(bytes: number): string {
  return trimGigabytes(bytes / BYTES_PER_GB);
}

/**
 * 점검 결과에 입힐 색을 고릅니다.
 * @param {CheckState} state - 점검 결과
 * @returns {RowTone} 맞으면 ok, 그 밖에는 warn
 */
export function checkTone(state: CheckState): RowTone {
  if (state === "ok") {
    return "ok";
  }
  return "warn";
}

/**
 * 대화 모델의 상태에 입힐 색을 고릅니다.
 * @param {ModelStatus | null} status - 모델의 상태. 자리가 비어 있으면 null
 * @returns {RowTone} 쓸 수 있으면 ok, 그 밖에는 warn
 */
export function chatModelTone(status: ModelStatus | null): RowTone {
  if (status === "available") {
    return "ok";
  }
  return "warn";
}

/**
 * 음성 모델의 상태에 입힐 색을 고릅니다.
 * @param {SpeechModelState} state - 음성 서버가 모델을 올린 상태
 * @returns {RowTone} 준비됐으면 ok, 그 밖에는 warn
 */
export function speechModelTone(state: SpeechModelState): RowTone {
  if (state === "ready") {
    return "ok";
  }
  return "warn";
}

/**
 * 지금 쓸 수 있는 모델의 수를 셉니다.
 * @param {SetupModels} models - 첫 설정이 보이는 모델들
 * @returns {number} 0부터 SETUP_MODEL_COUNT까지
 */
export function countReadyModels(models: SetupModels): number {
  let count = 0;
  if (models.chat !== null && models.chat.status === "available") {
    count += 1;
  }
  if (models.stt.state === "ready") {
    count += 1;
  }
  if (models.tts.state === "ready") {
    count += 1;
  }
  return count;
}

/**
 * 대화 자리에 쓸 수 있는 모델이 꽂혀 있는지 봅니다. 없으면 프라이데이가 답하지 못합니다.
 * @param {SetupModels} models - 첫 설정이 보이는 모델들
 * @returns {boolean} 꽂혀 있고 쓸 수 있으면 true
 */
export function hasChatModel(models: SetupModels): boolean {
  return models.chat !== null && models.chat.status === "available";
}
