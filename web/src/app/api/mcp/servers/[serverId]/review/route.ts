/**
 * @file route.ts
 * @description PUT /api/mcp/servers/{번호}/review — 도구마다 쓸지와 등급을 정해 검토를 마칩니다.
 * @module app/api/mcp/servers/[serverId]/review/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { reviewMcpServer } from "@/features/mcp/services/mcpServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/mcp/servers/[serverId]/review">;

/**
 * 검토 결과를 백엔드에 넘깁니다. 등급과 정의의 해시는 백엔드가 확인합니다.
 * @returns {Promise<Response>} 검토를 반영한 서버
 */
export const PUT = withLocalApi<Context>(async (request, context) => {
  const { serverId } = await context.params;
  const body = await readJsonObject(request);
  const result = await reviewMcpServer(requireUuid(serverId), body);
  return backendResultToResponse(result, getServerStrings());
});
