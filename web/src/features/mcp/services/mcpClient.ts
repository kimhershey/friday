/**
 * @file mcpClient.ts
 * @description 브라우저가 웹 서버(BFF)의 MCP 서버 등록부 API를 부릅니다.
 * @module features/mcp/services/mcpClient
 */

import {
  JSON_HEADERS,
  discardValue,
  parseResult,
  requestJson,
} from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseMcpServer, parseMcpServers } from "@/features/mcp/lib/mcpParse";
import { buildCreateBody } from "@/features/mcp/lib/mcpView";
import type { McpReviewItem, McpServer, McpServerDraft } from "@/features/mcp/types/mcp";

const SERVERS_API_PATH = "/api/mcp/servers";

/**
 * 서버 하나의 API 경로를 만듭니다.
 * @param {string} serverId - 서버 번호
 * @returns {string} API 경로
 */
function serverPath(serverId: string): string {
  return `${SERVERS_API_PATH}/${encodeURIComponent(serverId)}`;
}

/**
 * 등록한 서버와 그 도구를 가져옵니다.
 * @returns {Promise<ApiResult<McpServer[]>>} 서버의 목록 또는 오류 코드
 */
export async function requestMcpServers(): Promise<ApiResult<McpServer[]>> {
  return parseResult(await requestJson(SERVERS_API_PATH), parseMcpServers);
}

/**
 * 서버를 등록합니다. 백엔드가 그 명령으로 서버를 띄웁니다.
 * @param {McpServerDraft} draft - 확인을 마친 값
 * @returns {Promise<ApiResult<McpServer>>} 등록한 서버 또는 오류 코드
 */
export async function requestMcpServerAdd(draft: McpServerDraft): Promise<ApiResult<McpServer>> {
  const body = JSON.stringify(buildCreateBody(draft));
  const init = { method: "POST", headers: JSON_HEADERS, body };
  return parseResult(await requestJson(SERVERS_API_PATH, init), parseMcpServer);
}

/**
 * 서버의 정보와 도구 목록을 다시 조회합니다.
 * @param {string} serverId - 서버 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMcpServerInspect(serverId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(`${serverPath(serverId)}/inspect`, { method: "POST" }));
}

/**
 * 도구마다 쓸지와 등급을 정해 검토를 마칩니다.
 * @param {string} serverId - 서버 번호
 * @param {McpReviewItem[]} tools - 검토한 도구들
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMcpServerReview(
  serverId: string,
  tools: McpReviewItem[],
): Promise<ApiResult<null>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ tools }) };
  return discardValue(await requestJson(`${serverPath(serverId)}/review`, init));
}

/**
 * 서버를 켜거나 끕니다.
 * @param {string} serverId - 서버 번호
 * @param {boolean} enabled - 켤지
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMcpServerEnabled(
  serverId: string,
  enabled: boolean,
): Promise<ApiResult<null>> {
  const init = { method: "PATCH", headers: JSON_HEADERS, body: JSON.stringify({ enabled }) };
  return discardValue(await requestJson(serverPath(serverId), init));
}

/**
 * 서버가 PC 밖과 통신하는지의 표시를 바꿉니다.
 * @param {string} serverId - 서버 번호
 * @param {boolean} usesNetwork - PC 밖과 통신하는지
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMcpServerNetwork(
  serverId: string,
  usesNetwork: boolean,
): Promise<ApiResult<null>> {
  const body = JSON.stringify({ uses_network: usesNetwork });
  const init = { method: "PATCH", headers: JSON_HEADERS, body };
  return discardValue(await requestJson(serverPath(serverId), init));
}

/**
 * 서버를 등록부에서 지웁니다.
 * @param {string} serverId - 서버 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestMcpServerRemove(serverId: string): Promise<ApiResult<null>> {
  return discardValue(await requestJson(serverPath(serverId), { method: "DELETE" }));
}
