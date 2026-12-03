/**
 * @file route.ts
 * @description PATCH /api/schedules/{번호} — 예약을 고칩니다. DELETE — 예약을 지웁니다.
 * @module app/api/schedules/[scheduleId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { deleteSchedule, updateSchedule } from "@/features/schedule/services/scheduleServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/schedules/[scheduleId]">;

/**
 * 예약에서 적은 항목만 고칩니다.
 * @returns {Promise<Response>} 바뀐 예약
 */
export const PATCH = withLocalApi<Context>(async (request, context) => {
  const { scheduleId } = await context.params;
  const body = await readJsonObject(request);
  const result = await updateSchedule(requireUuid(scheduleId), body);
  return backendResultToResponse(result, getServerStrings());
});

/**
 * 예약 하나를 지웁니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { scheduleId } = await context.params;
  return backendResultToResponse(await deleteSchedule(requireUuid(scheduleId)), getServerStrings());
});
