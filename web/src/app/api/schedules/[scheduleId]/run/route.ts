/**
 * @file route.ts
 * @description POST /api/schedules/{번호}/run — 명령 예약을 지금 한 번 수행하게 합니다.
 * @module app/api/schedules/[scheduleId]/run/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { runScheduleNow } from "@/features/schedule/services/scheduleServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/schedules/[scheduleId]/run">;

/**
 * 예약 창의 "지금 한 번 실행" 단추를 백엔드에 전합니다. 수행은 기다리지 않습니다.
 * @returns {Promise<Response>} 넣은 수행 기록의 번호
 */
export const POST = withLocalApi<Context>(async (_request, context) => {
  const { scheduleId } = await context.params;
  return backendResultToResponse(await runScheduleNow(requireUuid(scheduleId)), getServerStrings());
});
