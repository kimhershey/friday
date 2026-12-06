/**
 * @file procedure.ts
 * @description 저장한 절차(AG-07)의 타입 — 이름을 붙여 저장한 여러 단계 작업입니다. 낱말은 백엔드(backend/app/schemas/procedures.py)와 같습니다.
 * @module features/procedures/types/procedure
 */

export type Procedure = {
  /** 절차 번호 */
  id: string;
  /** 사용자가 붙인 이름 */
  name: string;
  /** 차례대로 수행할 단계 */
  steps: string[];
  /** 지금까지 실행을 시작한 횟수 */
  runCount: number;
  /** 마지막으로 실행을 시작한 때. 실행한 적이 없으면 null */
  lastRunAt: string | null;
  /** 저장한 때 */
  createdAt: string;
  /** 마지막으로 고친 때 */
  updatedAt: string;
};

export type ProcedureBoard = {
  /** 저장한 절차. 이름의 순서입니다. */
  items: Procedure[];
  /** 저장할 수 있는 가장 많은 수 */
  limit: number;
};
