/**
 * @file evalsView.ts
 * @description "학습 결과물" 탭에 보일 평가의 상태와 점수의 글을 셈합니다.
 * @module features/models/lib/evalsView
 */

import type { EvalRun } from "@/features/models/types/evals";

const PERCENT = 100;
const POINT_STEPS = 10;
/** 내린 양 앞에 붙이는 빼기 표(시안의 글자). */
const MINUS_SIGN = "−";

/** 화면에 보일 평가의 상태. */
export type EvalState = "none" | "waiting" | "running" | "cancelling" | "done" | "failed";

/**
 * 가장 나중 평가로 화면에 보일 상태를 정합니다.
 * @param {EvalRun | null} run - 가장 나중 평가. 평가한 적이 없으면 null
 * @returns {EvalState} 상태
 */
export function evalStateOf(run: EvalRun | null): EvalState {
  if (run === null) {
    return "none";
  }
  if (run.status !== "running") {
    return run.status;
  }
  if (run.cancelRequested) {
    return "cancelling";
  }
  // 작업 실행기가 아직 집어 가지 않았으면 단계가 없습니다.
  return run.step === null ? "waiting" : "running";
}

/**
 * 진행 정도를 0에서 100 사이의 정수로 바꿉니다.
 * @param {number | null} progress - 진행 정도(0~1). 모르면 null
 * @returns {number} 백분율
 */
export function evalPercent(progress: number | null): number {
  if (progress === null) {
    return 0;
  }
  const bounded = Math.min(Math.max(progress, 0), 1);
  return Math.round(bounded * PERCENT);
}

/**
 * 점수(0~1)를 소수 한 자리의 백분율 글로 바꿉니다. 0.712는 "71.2"입니다.
 * @param {number} score - 점수(0~1)
 * @returns {string} 백분율의 숫자
 */
export function formatScore(score: number): string {
  return (score * PERCENT).toFixed(1);
}

/**
 * 점수가 바뀐 양(0~1)을 부호가 붙은 퍼센트포인트 글로 바꿉니다. 0.028은 "+2.8", -0.006은 "−0.6"입니다.
 * @param {number} delta - 바뀐 양
 * @returns {string} 부호와 숫자
 */
export function formatPoints(delta: number): string {
  const tenths = Math.round(delta * PERCENT * POINT_STEPS);
  if (tenths === 0) {
    return "0.0";
  }
  const sign = tenths > 0 ? "+" : MINUS_SIGN;
  return `${sign}${(Math.abs(tenths) / POINT_STEPS).toFixed(1)}`;
}

/**
 * 기준 값(0~1)을 퍼센트포인트의 숫자로 바꿉니다. 0.02는 "2"입니다.
 * @param {number} value - 기준 값
 * @returns {string} 숫자
 */
export function formatCriterion(value: number): string {
  return String(Math.round(value * PERCENT * POINT_STEPS) / POINT_STEPS);
}

/**
 * 초당 토큰 수를 소수 한 자리까지의 글로 바꿉니다. 23.0은 "23", 19.64는 "19.6"입니다.
 * @param {number} tokensPerSecond - 초당 토큰 수
 * @returns {string} 숫자
 */
export function formatSpeed(tokensPerSecond: number): string {
  return String(Math.round(tokensPerSecond * POINT_STEPS) / POINT_STEPS);
}
