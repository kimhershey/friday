/**
 * @file route.ts
 * @description GET /api/mcp/servers — 등록한 MCP 서버와 그 도구를 알립니다. POST — 서버를 등록합니다. 도구 창이 부릅니다.
 * @module app/api/mcp/servers/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { createMcpServer, fetchMcpServers } from "@/features/mcp/services/mcpServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 등록한 서버를 이름 순서로 답합니다.
 * @returns {Promise<Response>} 서버의 목록
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchMcpServers(), getServerStrings());
});

/**
 * 서버를 등록합니다. 이름과 명령의 모양은 백엔드가 확인하고, 서버를 띄워 도구 목록을 조회합니다.
 * @returns {Promise<Response>} 등록한 서버
 */
export const POST = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await createMcpServer(body), getServerStrings());
});
