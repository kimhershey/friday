/**
 * @file evals.ts
 * @description 모델 창의 "학습 결과물" 탭이 쓰는 평가, 교체 판정, 되돌리기의 타입입니다(TR-04).
 * @module features/models/types/evals
 */

/** 평가 한 번의 상태. */
export const EVAL_RUN_STATUSES = ["running", "done", "failed"] as const;

export type EvalRunStatus = (typeof EVAL_RUN_STATUSES)[number];

/** 교체를 제안하지 못하는 까닭. */
export const REPLACE_BLOCKERS = ["sets_differ", "gain_too_small", "set_dropped", "too_slow"] as const;

export type ReplaceBlocker = (typeof REPLACE_BLOCKERS)[number];

/** 학습 결과물 하나에 할 수 있는 동작. */
export const EVAL_ACTIONS = ["start", "cancel", "replace"] as const;

export type EvalAction = (typeof EVAL_ACTIONS)[number];

/** 모델의 가장 나중 평가. */
export type EvalRun = {
  id: string;
  status: EvalRunStatus;
  /** 전체 점수(0~1). 끝난 평가에만 있습니다. */
  score: number | null;
  /** 돌리는 중일 때의 단계. 차례를 기다리는 중이면 null */
  step: string | null;
  /** 돌리는 중일 때의 전체 진행 정도(0~1) */
  progress: number | null;
  /** 멈추기를 요청해 둔 상태인지 */
  cancelRequested: boolean;
  /** 실패한 까닭의 부호 */
  errorCode: string | null;
};

/** 세트 하나의 점수가 지금 모델에서 새 모델로 바뀐 양. */
export type SetChange = {
  setId: string;
  /** 바뀐 양. 내렸으면 음수 */
  delta: number;
};

/** 새 모델로 바꿔도 되는지의 판정. */
export type ReplaceVerdict = {
  recommended: boolean;
  /** 지금 모델의 전체 점수(0~1) */
  before: number;
  /** 새 모델의 전체 점수(0~1) */
  after: number;
  /** 오른 양. 내렸으면 음수 */
  gain: number;
  /** 가장 많이 내린(가장 적게 오른) 세트 */
  worstSet: SetChange | null;
  blockers: ReplaceBlocker[];
};

/** 평가의 대상이 되는 모델 하나. */
export type EvalModel = {
  modelId: string;
  name: string;
  /** 학습에 쓴 묶음의 버전(출처) */
  datasetVersion: string | null;
  /** 기반 모델의 이름. 어댑터는 함께 올리는 바탕 모델입니다. 적혀 있지 않으면 null */
  baseModel: string | null;
  /** 가져올 때 잰 초당 토큰 수 */
  tokensPerSecond: number | null;
  run: EvalRun | null;
  /** 지금 모델과 견준 판정. 두 모델의 평가가 모두 끝났을 때만 있습니다. */
  verdict: ReplaceVerdict | null;
};

/** 되돌리기를 누르면 일어날 일. */
export type RollbackTarget = {
  available: boolean;
  /** 되돌리면 다시 쓰게 될 모델의 이름 */
  modelName: string | null;
};

/** 교체를 제안하는 기준. */
export type EvalCriteria = {
  minGain: number;
  maxSetDrop: number;
  minTokensPerSecond: number;
};

/** "학습 결과물" 탭의 전체 값. */
export type EvalBoard = {
  /** 지금 대화에 쓰는 모델. 자리가 비어 있으면 null */
  baseline: EvalModel | null;
  /** 밖에서 학습해 가져온 모델들 */
  candidates: EvalModel[];
  rollback: RollbackTarget;
  criteria: EvalCriteria;
  /** 돌리는 중인 평가가 있는지 */
  isRunning: boolean;
};
