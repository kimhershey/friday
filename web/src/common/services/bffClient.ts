/**
 * @file bffClient.ts
 * @description 브라우저가 웹 서버(BFF)의 API를 부르고 답을 정해진 모양으로 읽는 공통 코드입니다.
 * @module common/services/bffClient
 */

import { parseApiError } from "@/common/lib/apiError";
import type { ApiResult } from "@/common/types/api";

const NO_CONTENT_STATUS = 204;

/** JSON 내용을 보낼 때의 요청 머리말. */
export const JSON_HEADERS = { "Content-Type": "application/json" } as const;

/** 웹 서버에 닿지 못했거나 답의 모양이 다를 때의 오류 코드. */
export const REQUEST_FAILED_CODE = "request_failed";

type Failure = Extract<ApiResult<never>, { ok: false }>;

export const REQUEST_FAILURE: Failure = { ok: false, code: REQUEST_FAILED_CODE };

/**
 * 오류 상태의 답에서 오류 코드와 딸린 값을 읽습니다.
 * @param {Response} response - 웹 서버의 오류 답
 * @returns {Promise<Failure>} 오류 코드. 읽지 못하면 일반 실패 코드
 */
async function readFailure(response: Response): Promise<Failure> {
  try {
    const error = parseApiError(await response.json());
    if (error === null) {
      return REQUEST_FAILURE;
    }
    return { ok: false, code: error.code, data: error.data };
  } catch {
    return REQUEST_FAILURE;
  }
}

/**
 * 웹 서버에 요청하고 JSON 답을 받습니다. 내용 없는 답(204)은 null로 돌려줍니다.
 * @param {string} path - API 경로
 * @param {RequestInit} [init] - 요청 설정
 * @returns {Promise<ApiResult<unknown>>} 답의 JSON 또는 오류 코드
 */
export async function requestJson(path: string, init: RequestInit = {}): Promise<ApiResult<unknown>> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", ...init });
  } catch {
    return REQUEST_FAILURE;
  }
  if (!response.ok) {
    return readFailure(response);
  }
  if (response.status === NO_CONTENT_STATUS) {
    return { ok: true, value: null };
  }
  try {
    return { ok: true, value: await response.json() };
  } catch {
    return REQUEST_FAILURE;
  }
}

/**
 * 답을 정해진 모양으로 읽습니다. 모양이 다르면 실패로 알립니다.
 * @param {ApiResult<unknown>} result - 웹 서버를 부른 결과
 * @param {(data: unknown) => T | null} parse - 모양을 확인해 읽는 함수
 * @returns {ApiResult<T>} 읽은 값 또는 오류 코드
 */
export function parseResult<T>(
  result: ApiResult<unknown>,
  parse: (data: unknown) => T | null,
): ApiResult<T> {
  if (!result.ok) {
    return result;
  }
  const value = parse(result.value);
  if (value === null) {
    return REQUEST_FAILURE;
  }
  return { ok: true, value };
}

/**
 * 내용 없는 답을 기대하는 요청의 결과를 성공 여부만 남겨 돌려줍니다.
 * @param {ApiResult<unknown>} result - 웹 서버를 부른 결과
 * @returns {ApiResult<null>} 성공 또는 오류 코드
 */
export function discardValue(result: ApiResult<unknown>): ApiResult<null> {
  return result.ok ? { ok: true, value: null } : result;
}
