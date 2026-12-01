/**
 * @file route.ts
 * @description PATCH /api/memories/{번호} — 기억을 고치거나 확인합니다. DELETE — 기억을 지웁니다.
 * @module app/api/memories/[memoryId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteMemory, updateMemory } from "@/features/memory/services/memoryServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/memories/[memoryId]">;

/**
 * 기억의 글을 고치거나, 확인을 기다리던 기억을 쓰기로 합니다.
 * @returns {Promise<Response>} 바뀐 기억
 */
export const PATCH = withLocalApi<Context>(async (request, context) => {
  const { memoryId } = await context.params;
  const body = await readJsonObject(request);
  const result = await updateMemory(requireUuid(memoryId), body);
  return backendResultToResponse(result, getServerStrings());
});

/**
 * 기억 한 건을 지웁니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { memoryId } = await context.params;
  return backendResultToResponse(await deleteMemory(requireUuid(memoryId)), getServerStrings());
});
