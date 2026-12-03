/**
 * @file route.ts
 * @description POST /api/alarms/{번호}/snooze — 울리는 알람이나 알림 하나를 조금 뒤로 미룹니다.
 * @module app/api/alarms/[runId]/snooze/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, requireUuid, withLocalApi } from "@/common/server/localApi";
import { snoozeAlarm } from "@/features/notice/services/noticeServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/alarms/[runId]/snooze">;

/**
 * 화면의 "5분 뒤 다시" 단추를 백엔드에 전합니다. 미루는 시간의 한도는 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 실제로 미룬 시간
 */
export const POST = withLocalApi<Context>(async (request, context) => {
  const { runId } = await context.params;
  const body = await readJsonObject(request);
  const result = await snoozeAlarm(requireUuid(runId), body);
  return backendResultToResponse(result, getServerStrings());
});
