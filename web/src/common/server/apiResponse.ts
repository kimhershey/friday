/**
 * @file apiResponse.ts
 * @description API 응답의 공통 모양을 만듭니다. 오류의 모양은 백엔드와 같습니다.
 * @module common/server/apiResponse
 */

import "server-only";

import type { ApiErrorBody, ApiErrorData } from "@/common/types/api";
import type { BackendResult, BackendStreamResult } from "@/common/types/backend";
import type { LocaleStrings } from "@/i18n/types";

/** 상태 정보는 매번 새로 물어야 하므로 저장해 두지 않게 합니다. */
const NO_STORE_HEADERS = { "Cache-Control": "no-store" } as const;

const NO_CONTENT_STATUS = 204;
const BAD_GATEWAY_STATUS = 502;
const SERVICE_UNAVAILABLE_STATUS = 503;

type RejectedResult = Extract<BackendResult | BackendStreamResult, { kind: "rejected" }>;

/**
 * 성공 응답을 만듭니다.
 * @param {unknown} body - 응답 내용
 * @param {number} [status] - HTTP 상태 코드
 * @returns {Response} JSON 응답
 */
export function jsonOk(body: unknown, status: number = 200): Response {
  return Response.json(body, { status, headers: NO_STORE_HEADERS });
}

/**
 * 오류 응답을 만듭니다.
 * @param {number} status - HTTP 상태 코드
 * @param {string} code - 프로그램이 구분하는 오류 코드
 * @param {string} detail - 사람이 읽는 설명. 비밀 값을 넣지 않습니다.
 * @param {ApiErrorData} [data] - 오류에 딸린 값
 * @returns {Response} JSON 오류 응답
 */
export function jsonError(
  status: number,
  code: string,
  detail: string,
  data?: ApiErrorData,
): Response {
  const body: ApiErrorBody = { error: data === undefined ? { code, detail } : { code, detail, data } };
  return Response.json(body, { status, headers: NO_STORE_HEADERS });
}

/**
 * 백엔드가 거절한 요청을 같은 상태 코드와 오류 코드로 답합니다.
 * @param {RejectedResult} result - 백엔드의 거절
 * @param {LocaleStrings} strings - 서버 표시 언어의 문구
 * @returns {Response} JSON 오류 응답
 */
export function backendRejection(result: RejectedResult, strings: LocaleStrings): Response {
  // 백엔드의 서비스 토큰 거절(401, 403)은 브라우저의 잘못이 아니므로 웹 서버의 설정 문제로 알립니다.
  const isTokenRejected = result.status === 401 || result.status === 403;
  if (isTokenRejected || result.error === undefined) {
    return jsonError(BAD_GATEWAY_STATUS, "backend_rejected", strings.errors.backendRejected);
  }
  return jsonError(result.status, result.error.code, result.error.detail, result.error.data);
}

/**
 * 백엔드에 닿지 못했다고 답합니다.
 * @param {LocaleStrings} strings - 서버 표시 언어의 문구
 * @returns {Response} JSON 오류 응답
 */
export function backendUnreachable(strings: LocaleStrings): Response {
  return jsonError(
    SERVICE_UNAVAILABLE_STATUS,
    "backend_unreachable",
    strings.errors.backendUnreachable,
  );
}

/**
 * 백엔드를 부른 결과를 브라우저에 보낼 응답으로 바꿉니다.
 * @param {BackendResult} result - 백엔드를 부른 결과
 * @param {LocaleStrings} strings - 서버 표시 언어의 문구
 * @returns {Response} 백엔드의 답과 같은 상태 코드의 응답
 */
export function backendResultToResponse(result: BackendResult, strings: LocaleStrings): Response {
  if (result.kind === "unreachable") {
    return backendUnreachable(strings);
  }
  if (result.kind === "rejected") {
    return backendRejection(result, strings);
  }
  if (result.data === null) {
    return new Response(null, { status: NO_CONTENT_STATUS, headers: NO_STORE_HEADERS });
  }
  return jsonOk(result.data, result.status);
}
