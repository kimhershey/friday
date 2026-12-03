/**
 * @file route.ts
 * @description POST /api/alarms/{번호}/dismiss — 울리는 알람이나 알림 하나를 끕니다.
 * @module app/api/alarms/[runId]/dismiss/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { dismissAlarm } from "@/features/notice/services/noticeServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/alarms/[runId]/dismiss">;

/**
 * 화면의 "끄기" 단추를 백엔드에 전합니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { runId } = await context.params;
  return backendResultToResponse(await dismissAlarm(requireUuid(runId)), getServerStrings());
});
