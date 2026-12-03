/**
 * @file route.ts
 * @description GET /api/schedules — 예약 목록을 줍니다. POST — 예약을 만듭니다.
 * @module app/api/schedules/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { readJsonObject, withLocalApi } from "@/common/server/localApi";
import { createSchedule, fetchSchedules } from "@/features/schedule/services/scheduleServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 예약을 먼저 돌아오는 것부터 모두 줍니다.
 * @returns {Promise<Response>} 예약 목록과 다음에 PC를 깨우는 시각
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchSchedules(), getServerStrings());
});

/**
 * 예약을 만듭니다. 값이 종류와 맞는지는 백엔드가 확인합니다.
 * @returns {Promise<Response>} 만든 예약
 */
export const POST = withLocalApi(async (request) => {
  const body = await readJsonObject(request);
  return backendResultToResponse(await createSchedule(body), getServerStrings());
});
