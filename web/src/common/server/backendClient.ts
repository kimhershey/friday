/**
 * @file backendClient.ts
 * @description 웹 서버가 백엔드(FastAPI)를 부르는 한 곳입니다(IF-02).
 * @module common/server/backendClient
 *
 * 브라우저는 백엔드에 직접 붙지 않습니다. 서비스 토큰은 여기서만 붙이고 브라우저로 내보내지 않습니다.
 */

import "server-only";

import { readBackendConnection } from "@/common/server/serverConfig";
import type { BackendResult } from "@/common/types/backend";

const DEFAULT_TIMEOUT_MS = 3000;

export type BackendRequestOptions = {
  /** 답을 기다리는 시간(ms) */
  timeoutMs?: number;
};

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
  const connection = readBackendConnection();
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  // 1) 서비스 토큰을 붙여 요청합니다. 닿지 못하면 오류 대신 결과로 알립니다.
  let response: Response;
  try {
    response = await fetch(`${connection.baseUrl}${path}`, {
      headers: { Authorization: `Bearer ${connection.serviceToken}` },
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    return { kind: "unreachable" };
  }

  // 2) 오류 상태는 상태 코드만 넘깁니다.
  if (!response.ok) {
    return { kind: "rejected", status: response.status };
  }

  // 3) 내용이 JSON이 아니면 백엔드가 아닌 다른 것이 답한 것으로 봅니다.
  try {
    return { kind: "ok", data: await response.json() };
  } catch {
    return { kind: "unreachable" };
  }
}
