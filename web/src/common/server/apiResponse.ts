/**
 * @file apiResponse.ts
 * @description API 응답의 공통 모양을 만듭니다. 오류의 모양은 백엔드와 같습니다.
 * @module common/server/apiResponse
 */

import "server-only";

import type { ApiErrorBody } from "@/common/types/api";

/** 상태 정보는 매번 새로 물어야 하므로 저장해 두지 않게 합니다. */
const NO_STORE_HEADERS = { "Cache-Control": "no-store" } as const;

/**
 * 성공 응답을 만듭니다.
 * @param {unknown} body - 응답 내용
 * @returns {Response} JSON 응답
 */
export function jsonOk(body: unknown): Response {
  return Response.json(body, { headers: NO_STORE_HEADERS });
}

/**
 * 오류 응답을 만듭니다.
 * @param {number} status - HTTP 상태 코드
 * @param {string} code - 프로그램이 구분하는 오류 코드
 * @param {string} detail - 사람이 읽는 설명. 비밀 값을 넣지 않습니다.
 * @returns {Response} JSON 오류 응답
 */
export function jsonError(status: number, code: string, detail: string): Response {
  const body: ApiErrorBody = { error: { code, detail } };
  return Response.json(body, { status, headers: NO_STORE_HEADERS });
}
