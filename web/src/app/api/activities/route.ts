/**
 * @file route.ts
 * @description GET /api/activities — 활동 기록을 조건에 맞게 알립니다. 활동 기록 창이 부릅니다.
 * @module app/api/activities/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, withLocalApi } from "@/common/server/localApi";
import { sanitizeActivityQuery } from "@/features/activity/lib/activityQuery";
import { fetchActivities } from "@/features/activity/services/activityServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 활동 기록을 새것부터 답합니다. 아는 항목과 올바른 값만 백엔드로 넘깁니다.
 * @returns {Promise<Response>} 기록 목록과 전체 건수
 */
export const GET = withLocalApi(async (request) => {
  const query = sanitizeActivityQuery(new URL(request.url).searchParams);
  if (query === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await fetchActivities(query), getServerStrings());
});
