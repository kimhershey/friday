/**
 * @file route.ts
 * @description PATCH /api/mcp/servers/{번호} — 서버를 켜거나 끄고 PC 밖 통신 표시를 바꿉니다. DELETE — 서버를 지웁니다.
 * @module app/api/mcp/servers/[serverId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteMcpServer, updateMcpServer } from "@/features/mcp/services/mcpServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/mcp/servers/[serverId]">;

/**
 * 서버를 켜거나 끄고, PC 밖 통신 표시를 바꿉니다.
 * @returns {Promise<Response>} 바뀐 서버
 */
export const PATCH = withLocalApi<Context>(async (request, context) => {
  const { serverId } = await context.params;
  const body = await readJsonObject(request);
  const result = await updateMcpServer(requireUuid(serverId), body);
  return backendResultToResponse(result, getServerStrings());
});

/**
 * 서버를 등록부에서 지웁니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { serverId } = await context.params;
  return backendResultToResponse(await deleteMcpServer(requireUuid(serverId)), getServerStrings());
});
