/**
 * @file backendClient.ts
 * @description 웹 서버가 백엔드(FastAPI)를 부르는 한 곳입니다(IF-02).
 * @module common/server/backendClient
 *
 * 브라우저는 백엔드에 직접 붙지 않습니다. 서비스 토큰은 여기서만 붙이고 브라우저로 내보내지 않습니다.
 */

import "server-only";

import { parseApiError } from "@/common/lib/apiError";
import { readBackendConnection } from "@/common/server/serverConfig";
import type { ApiError } from "@/common/types/api";
import type { BackendResult, BackendStreamResult } from "@/common/types/backend";

const DEFAULT_TIMEOUT_MS = 3000;
const NO_CONTENT_STATUS = 204;

export type BackendMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export type BackendRequestOptions = {
  /** 답을 기다리는 시간(ms) */
  timeoutMs?: number;
  /** JSON으로 보낼 내용 */
  body?: unknown;
};

/**
 * 요청에 붙일 머리말을 만듭니다. 서비스 토큰은 여기서만 붙입니다.
 * @param {string} serviceToken - IF-02의 서비스 토큰
 * @param {boolean} hasBody - 보낼 내용이 있는지
 * @returns {Record<string, string>} 요청 머리말
 */
function buildHeaders(serviceToken: string, hasBody: boolean): Record<string, string> {
  const headers: Record<string, string> = { Authorization: `Bearer ${serviceToken}` };
  if (hasBody) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

/**
 * 오류 상태의 답에서 오류의 모양을 읽습니다. 읽지 못하면 상태 코드만 남깁니다.
 * @param {Response} response - 백엔드의 오류 답
 * @returns {Promise<ApiError | undefined>} 읽은 오류
 */
async function readRejection(response: Response): Promise<ApiError | undefined> {
  try {
    return parseApiError(await response.json()) ?? undefined;
  } catch {
    return undefined;
  }
}

/**
 * 백엔드에 요청을 보내고 JSON 답을 받습니다.
 * @param {BackendMethod} method - HTTP 메서드
 * @param {string} path - "/models" 같은 백엔드 경로
 * @param {BackendRequestOptions} [options] - 보낼 내용과 기다리는 시간
 * @returns {Promise<BackendResult>} 답, 거절, 닿지 못함 가운데 하나
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function requestBackendJson(
  method: BackendMethod,
  path: string,
  options: BackendRequestOptions = {},
): Promise<BackendResult> {
  const connection = readBackendConnection();
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const hasBody = options.body !== undefined;

  // 1) 서비스 토큰을 붙여 요청합니다. 닿지 못하면 오류 대신 결과로 알립니다.
  let response: Response;
  try {
    response = await fetch(`${connection.baseUrl}${path}`, {
      method,
      headers: buildHeaders(connection.serviceToken, hasBody),
      body: hasBody ? JSON.stringify(options.body) : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    return { kind: "unreachable" };
  }

  // 2) 오류 상태는 상태 코드와, 읽을 수 있으면 오류 코드를 넘깁니다.
  if (!response.ok) {
    return { kind: "rejected", status: response.status, error: await readRejection(response) };
  }
  if (response.status === NO_CONTENT_STATUS) {
    return { kind: "ok", status: response.status, data: null };
  }

  // 3) 내용이 JSON이 아니면 백엔드가 아닌 다른 것이 답한 것으로 봅니다.
  try {
    return { kind: "ok", status: response.status, data: await response.json() };
  } catch {
    return { kind: "unreachable" };
  }
}

/**
 * 백엔드에 GET 요청을 보내고 JSON 답을 받습니다.
 * @param {string} path - "/health/ready" 같은 백엔드 경로
 * @param {BackendRequestOptions} [options] - 기다리는 시간
 * @returns {Promise<BackendResult>} 답, 거절, 닿지 못함 가운데 하나
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function getBackendJson(
  path: string,
  options: BackendRequestOptions = {},
): Promise<BackendResult> {
  return requestBackendJson("GET", path, options);
}

/**
 * 열린 요청의 답을 사건 스트림의 결과로 바꿉니다.
 * @param {Promise<Response>} pending - 백엔드에 보낸 요청
 * @returns {Promise<BackendStreamResult>} 스트림, 거절, 닿지 못함 가운데 하나
 */
async function readStreamResponse(pending: Promise<Response>): Promise<BackendStreamResult> {
  let response: Response;
  try {
    response = await pending;
  } catch {
    return { kind: "unreachable" };
  }

  if (!response.ok) {
    return { kind: "rejected", status: response.status, error: await readRejection(response) };
  }
  if (response.body === null) {
    return { kind: "unreachable" };
  }
  return { kind: "stream", body: response.body };
}

/**
 * 백엔드에 요청을 보내고 답을 사건 스트림으로 받습니다. 받는 쪽이 끊으면 백엔드로 가는 연결도 끊습니다.
 * @param {string} path - 백엔드 경로
 * @param {unknown} body - JSON으로 보낼 내용
 * @param {AbortSignal} signal - 브라우저가 연결을 끊었을 때 켜지는 신호
 * @returns {Promise<BackendStreamResult>} 스트림, 거절, 닿지 못함 가운데 하나
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function openBackendStream(
  path: string,
  body: unknown,
  signal: AbortSignal,
): Promise<BackendStreamResult> {
  const connection = readBackendConnection();

  // 답이 길게 이어지므로 전체 시간 제한은 두지 않고, 끊는 신호만 넘깁니다.
  return readStreamResponse(
    fetch(`${connection.baseUrl}${path}`, {
      method: "POST",
      headers: buildHeaders(connection.serviceToken, true),
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    }),
  );
}

/**
 * 백엔드가 끝없이 내보내는 사건 스트림(상태 스트림)을 엽니다. 받는 쪽이 끊으면 백엔드로 가는 연결도 끊습니다.
 * @param {string} path - 백엔드 경로
 * @param {AbortSignal} signal - 브라우저가 연결을 끊었을 때 켜지는 신호
 * @returns {Promise<BackendStreamResult>} 스트림, 거절, 닿지 못함 가운데 하나
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function openBackendEventStream(
  path: string,
  signal: AbortSignal,
): Promise<BackendStreamResult> {
  const connection = readBackendConnection();

  return readStreamResponse(
    fetch(`${connection.baseUrl}${path}`, {
      method: "GET",
      headers: buildHeaders(connection.serviceToken, false),
      cache: "no-store",
      signal,
    }),
  );
}

/**
 * 브라우저가 모델 파일을 올릴 백엔드의 주소를 만듭니다(IF-10). 서비스 토큰은 넣지 않습니다.
 * @param {string} uploadPath - 백엔드가 알려 준 올리기 경로("/uploads/models/<번호>")
 * @returns {string} 브라우저가 PUT으로 올릴 주소
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export function buildBackendUploadUrl(uploadPath: string): string {
  return `${readBackendConnection().baseUrl}${uploadPath}`;
}
