/**
 * @file yieldSettings.ts
 * @description 설정 창의 운영 모드 탭이 다루는, GPU를 양보하는 규칙의 모양입니다. 백엔드(backend/app/schemas/yield_settings.py)와 같습니다.
 * @module features/settings/types/yieldSettings
 */

/** GPU를 양보하는 방식. small_model은 작은 모델로 바꾸고, unload는 GPU에 올린 것을 모두 내립니다. */
export const YIELD_METHODS = ["small_model", "unload"] as const;

export type YieldMethod = (typeof YIELD_METHODS)[number];

export type YieldSettings = {
  /** 양보하는 방식 */
  method: YieldMethod;
  /** 양보할 프로그램의 실행 파일 이름. 하나라도 켜져 있으면 양보합니다. */
  programs: string[];
  /** 적을 수 있는 프로그램의 수 */
  maxPrograms: number;
};

/** 프로그램을 더하려 할 때 틀린 곳. */
export type ProgramDraftProblem = "empty" | "shape" | "duplicate" | "full";
