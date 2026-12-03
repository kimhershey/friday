/**
 * @file mcpServer.ts
 * @description 웹 서버 쪽에서 백엔드의 MCP 서버 등록부 API(IF-02)를 부릅니다.
 * @module features/mcp/services/mcpServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const SERVERS_PATH = "/mcp/servers";

/**
 * 서버 프로세스를 띄우는 요청을 기다리는 시간(ms).
 * 백엔드가 서버의 첫 답을 기다리는 시간(FRIDAY_MCP_CONNECT_TIMEOUT_SECONDS, 기본 30초)보다 길게 둡니다.
 */
const START_TIMEOUT_MS = 60_000;

/**
 * 등록한 서버와 그 도구를 묻습니다.
 * @returns {Promise<BackendResult>} 서버의 목록(이름 순서)
 */
export function fetchMcpServers(): Promise<BackendResult> {
  return requestBackendJson("GET", SERVERS_PATH);
}

/**
 * 서버를 등록합니다. 백엔드가 서버를 띄워 정보와 도구 목록을 조회합니다.
 * @param {Record<string, unknown>} body - 이름, 실행 명령, 환경변수의 이름, PC 밖 통신 여부
 * @returns {Promise<BackendResult>} 등록한 서버
 */
export function createMcpServer(body: Record<string, unknown>): Promise<BackendResult> {
  return requestBackendJson("POST", SERVERS_PATH, { body, timeoutMs: START_TIMEOUT_MS });
}

/**
 * 서버의 정보와 도구 목록을 다시 조회합니다.
 * @param {string} serverId - 확인된 서버 번호
 * @returns {Promise<BackendResult>} 조회한 서버
 */
export function inspectMcpServer(serverId: string): Promise<BackendResult> {
  const path = `${SERVERS_PATH}/${serverId}/inspect`;
  return requestBackendJson("POST", path, { timeoutMs: START_TIMEOUT_MS });
}

/**
 * 도구마다 쓸지와 등급을 정합니다.
 * @param {string} serverId - 확인된 서버 번호
 * @param {Record<string, unknown>} body - 검토한 도구들
 * @returns {Promise<BackendResult>} 검토를 반영한 서버
 */
export function reviewMcpServer(
  serverId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  return requestBackendJson("PUT", `${SERVERS_PATH}/${serverId}/review`, { body });
}

/**
 * 서버를 켜거나 끄고, PC 밖 통신 표시를 바꿉니다. 켤 때는 백엔드가 서버를 다시 조회합니다.
 * @param {string} serverId - 확인된 서버 번호
 * @param {Record<string, unknown>} body - 바꿀 항목
 * @returns {Promise<BackendResult>} 바뀐 서버
 */
export function updateMcpServer(
  serverId: string,
  body: Record<string, unknown>,
): Promise<BackendResult> {
  const path = `${SERVERS_PATH}/${serverId}`;
  return requestBackendJson("PATCH", path, { body, timeoutMs: START_TIMEOUT_MS });
}

/**
 * 서버를 등록부에서 지웁니다.
 * @param {string} serverId - 확인된 서버 번호
 * @returns {Promise<BackendResult>} 내용 없는 답
 */
export function deleteMcpServer(serverId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${SERVERS_PATH}/${serverId}`);
}
