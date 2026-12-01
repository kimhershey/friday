/**
 * @file serverConfig.ts
 * @description 웹 서버가 백엔드에 붙을 때 쓰는 설정(IF-02)을 읽고 검증합니다.
 * @module common/server/serverConfig
 */

import "server-only";

import { readEnv } from "@/common/server/env";
import { isLoopbackHostname } from "@/common/server/loopbackGuard";

const BACKEND_HOST_VARIABLE = "FRIDAY_BACKEND_HOST";
const BACKEND_PORT_VARIABLE = "FRIDAY_BACKEND_PORT";
const WEB_BACKEND_TOKEN_VARIABLE = "FRIDAY_IF02_WEB_BACKEND_TOKEN";

/** 공용 설정(shared/config)의 기본값과 같습니다. */
const DEFAULT_BACKEND_HOST = "127.0.0.1";
const DEFAULT_BACKEND_PORT = 8000;
const MIN_SERVICE_TOKEN_LENGTH = 32;
const MAX_PORT = 65535;

export type BackendConnection = {
  /** 백엔드의 기준 주소 */
  baseUrl: string;
  /** IF-02의 서비스 토큰. 로그와 응답에 넣지 않습니다. */
  serviceToken: string;
};

/** 설정이 없거나 올바르지 않을 때의 오류. 값은 담지 않고 환경변수 이름만 담습니다. */
export class ServerConfigError extends Error {
  readonly variable: string;

  constructor(variable: string) {
    super(`invalid server configuration: ${variable}`);
    this.name = "ServerConfigError";
    this.variable = variable;
  }
}

/**
 * 백엔드의 주소(호스트)를 읽습니다. 이 PC 안의 주소만 받습니다(NF-08).
 * @returns {string} 백엔드 호스트
 * @throws {ServerConfigError} 이 PC 밖의 주소일 때
 */
function readBackendHost(): string {
  const host = readEnv(BACKEND_HOST_VARIABLE) ?? DEFAULT_BACKEND_HOST;
  if (!isLoopbackHostname(host)) {
    throw new ServerConfigError(BACKEND_HOST_VARIABLE);
  }
  return host;
}

/**
 * 백엔드의 포트를 읽습니다.
 * @returns {number} 백엔드 포트
 * @throws {ServerConfigError} 포트 번호가 아닐 때
 */
function readBackendPort(): number {
  const raw = readEnv(BACKEND_PORT_VARIABLE);
  if (raw === undefined) {
    return DEFAULT_BACKEND_PORT;
  }
  const port = Number(raw);
  const isValidPort = Number.isInteger(port) && port >= 1 && port <= MAX_PORT;
  if (!isValidPort) {
    throw new ServerConfigError(BACKEND_PORT_VARIABLE);
  }
  return port;
}

/**
 * 백엔드에 붙을 때 쓰는 주소와 서비스 토큰을 읽습니다.
 * @returns {BackendConnection} 백엔드 연결 설정
 * @throws {ServerConfigError} 값이 없거나 올바르지 않을 때
 */
export function readBackendConnection(): BackendConnection {
  const host = readBackendHost();
  const port = readBackendPort();

  const serviceToken = readEnv(WEB_BACKEND_TOKEN_VARIABLE);
  if (serviceToken === undefined || serviceToken.length < MIN_SERVICE_TOKEN_LENGTH) {
    throw new ServerConfigError(WEB_BACKEND_TOKEN_VARIABLE);
  }

  // IPv6 주소는 주소 안에서 대괄호로 감쌉니다.
  const urlHost = host.includes(":") ? `[${host}]` : host;
  return { baseUrl: `http://${urlHost}:${port}`, serviceToken };
}
