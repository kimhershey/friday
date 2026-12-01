/**
 * @file backend.ts
 * @description 웹 서버가 백엔드를 부른 결과의 타입입니다.
 * @module common/types/backend
 */

export type BackendResult =
  /** 백엔드가 2xx로 답함 */
  | { kind: "ok"; data: unknown }
  /** 백엔드가 오류 상태로 답함 */
  | { kind: "rejected"; status: number }
  /** 백엔드에 닿지 못함(내려가 있거나 답이 늦음) */
  | { kind: "unreachable" };
