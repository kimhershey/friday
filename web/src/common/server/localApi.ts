/**
 * @file localApi.ts
 * @description API route를 감싸 권한 확인과 오류 처리를 한 곳에서 합니다.
 * @module common/server/localApi
 *
 * 권한은 화면뿐 아니라 API에서도 확인합니다. 로그인이 없으므로 "이 PC 안의 같은 출처에서, 프라이데이가
 * 띄운 화면에서 온 요청"이 권한 기준입니다(NF-08). 화면 토큰은 common/server/screenAccess가 판단합니다.
 */

import "server-only";

import { isRecord } from "@/common/lib/apiError";
import { jsonError } from "@/common/server/apiResponse";
import { checkLocalRequest } from "@/common/server/loopbackGuard";
import { isFromFridayScreen } from "@/common/server/screenTokens";
import { ServerConfigError } from "@/common/server/serverConfig";
import { getServerStrings } from "@/i18n/server";
import type { LocaleStrings } from "@/i18n/types";

/** 요청 내용으로 받는 가장 큰 크기. 대화의 말이 가장 길고, 그것도 이 안에 듭니다. */
const MAX_BODY_BYTES = 256 * 1024;

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type ApiHandler<Context> = (request: Request, context: Context) => Promise<Response>;

/** 요청이 받아들일 수 없는 모양일 때 처리기가 던지는 오류. 400으로 답합니다. */
export class InvalidRequestError extends Error {
  constructor() {
    super("invalid request");
    this.name = "InvalidRequestError";
  }
}

/**
 * API 처리기를 감싸, 이 PC 밖이나 다른 출처, 프라이데이가 띄우지 않은 화면의 요청을 막고 오류를 공통 모양으로 답합니다.
 * @param {ApiHandler<Context>} handler - 실제 일을 하는 처리기
 * @returns {ApiHandler<Context>} 권한 확인과 오류 처리가 붙은 처리기
 */
export function withLocalApi<Context = unknown>(handler: ApiHandler<Context>): ApiHandler<Context> {
  return async (request, context) => {
    const strings = getServerStrings();

    // 1) 이 PC 안의 같은 출처에서 온 요청인지 확인합니다.
    const check = checkLocalRequest(request.headers, { requireSameOrigin: true });
    if (!check.isAllowed) {
      return jsonError(403, "forbidden_request", strings.errors.forbiddenRequest);
    }

    // 2) 화면 토큰을 정했으면 프라이데이가 띄운 화면에서 온 요청인지 확인합니다.
    if (!isFromFridayScreen(request)) {
      return jsonError(403, "screen_token_required", strings.errors.screenTokenRequired);
    }

    // 3) 처리기를 부르고, 예상한 오류는 공통 모양으로 답합니다.
    try {
      return await handler(request, context);
    } catch (error) {
      return handleError(error, strings);
    }
  };
}

/**
 * 처리기가 던진 오류를 공통 모양의 응답으로 바꿉니다.
 * @param {unknown} error - 처리기가 던진 값
 * @param {LocaleStrings} strings - 서버 표시 언어의 문구
 * @returns {Response} JSON 오류 응답
 */
function handleError(error: unknown, strings: LocaleStrings): Response {
  if (error instanceof InvalidRequestError) {
    return jsonError(400, "invalid_request", strings.errors.invalidRequest);
  }
  if (error instanceof ServerConfigError) {
    // 값은 남기지 않고 어느 환경변수인지만 남깁니다.
    console.error(`[web] invalid configuration: ${error.variable}`);
    return jsonError(500, "config_invalid", strings.errors.configInvalid);
  }
  console.error("[web] unhandled API error", error instanceof Error ? error.name : "unknown");
  return jsonError(500, "internal_error", strings.errors.internal);
}

/**
 * 요청 내용을 JSON 객체로 읽습니다.
 * @param {Request} request - 들어온 요청
 * @returns {Promise<Record<string, unknown>>} 요청 내용
 * @throws {InvalidRequestError} 너무 크거나 JSON 객체가 아닐 때
 */
export async function readJsonObject(request: Request): Promise<Record<string, unknown>> {
  // 1) 크기를 먼저 봅니다. 길이를 알리지 않은 요청도 읽은 뒤에 다시 확인합니다.
  const declaredLength = Number(request.headers.get("content-length") ?? "0");
  if (declaredLength > MAX_BODY_BYTES) {
    throw new InvalidRequestError();
  }
  const text = await request.text();
  if (text.length > MAX_BODY_BYTES) {
    throw new InvalidRequestError();
  }

  // 2) JSON 객체만 받습니다.
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    throw new InvalidRequestError();
  }
  if (!isRecord(body)) {
    throw new InvalidRequestError();
  }
  return body;
}

/**
 * 경로의 번호가 UUID 모양인지 확인합니다. 다른 글자가 백엔드의 경로에 섞이지 않게 합니다.
 * @param {string} value - 경로에서 꺼낸 값
 * @returns {string} 확인한 번호
 * @throws {InvalidRequestError} UUID 모양이 아닐 때
 */
export function requireUuid(value: string): string {
  if (!UUID_PATTERN.test(value)) {
    throw new InvalidRequestError();
  }
  return value.toLowerCase();
}

/**
 * 경로의 값이 정해진 낱말 가운데 하나인지 확인합니다.
 * @param {string} value - 경로에서 꺼낸 값
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @returns {T} 확인한 낱말
 * @throws {InvalidRequestError} 목록에 없는 값일 때
 */
export function requireOneOf<T extends string>(value: string, allowed: readonly T[]): T {
  const found = allowed.find((item) => item === value);
  if (found === undefined) {
    throw new InvalidRequestError();
  }
  return found;
}
