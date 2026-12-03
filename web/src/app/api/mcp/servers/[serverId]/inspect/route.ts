/**
 * @file route.ts
 * @description POST /api/mcp/servers/{번호}/inspect — 서버의 정보와 도구 목록을 다시 조회합니다.
 * @module app/api/mcp/servers/[serverId]/inspect/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { inspectMcpServer } from "@/features/mcp/services/mcpServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/mcp/servers/[serverId]/inspect">;

/**
 * 서버를 다시 조회합니다. 승인한 정의가 바뀐 도구는 백엔드가 막습니다.
 * @returns {Promise<Response>} 조회한 서버
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { serverId } = await context.params;
  const result = await inspectMcpServer(requireUuid(serverId));
  return backendResultToResponse(result, getServerStrings());
});
