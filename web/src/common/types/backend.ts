/**
 * @file backend.ts
 * @description 웹 서버가 백엔드를 부른 결과의 타입입니다.
 * @module common/types/backend
 */

import type { ApiError } from "@/common/types/api";

export type BackendResult =
  /** 백엔드가 2xx로 답함. 내용이 없는 답(204)이면 data는 null */
  | { kind: "ok"; data: unknown; status?: number }
  /** 백엔드가 오류 상태로 답함. 오류의 모양을 읽었으면 error에 담습니다. */
  | { kind: "rejected"; status: number; error?: ApiError }
  /** 백엔드에 닿지 못함(내려가 있거나 답이 늦음) */
  | { kind: "unreachable" };

export type BackendStreamResult =
  /** 백엔드가 스트림을 열었음 */
  | { kind: "stream"; body: ReadableStream<Uint8Array> }
  | { kind: "rejected"; status: number; error?: ApiError }
  | { kind: "unreachable" };
