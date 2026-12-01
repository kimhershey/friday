/**
 * @file activityClient.ts
 * @description 브라우저가 웹 서버(BFF)의 활동 기록 API를 부릅니다.
 * @module features/activity/services/activityClient
 */

import { parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseActivityPage } from "@/features/activity/lib/activityParse";
import { buildActivityQuery, RECENT_ACTIVITY_COUNT } from "@/features/activity/lib/activityQuery";
import {
  DEFAULT_ACTIVITY_FILTERS,
  type ActivityFilters,
  type ActivityPage,
} from "@/features/activity/types/activity";

const ACTIVITIES_API_PATH = "/api/activities";

/**
 * 조건에 맞는 활동 기록을 새것부터 가져옵니다.
 * @param {ActivityFilters} filters - 거르는 조건
 * @param {number} offset - 건너뛸 건수
 * @returns {Promise<ApiResult<ActivityPage>>} 기록 목록과 전체 건수
 */
export async function requestActivities(
  filters: ActivityFilters,
  offset: number,
): Promise<ApiResult<ActivityPage>> {
  const query = buildActivityQuery(filters, offset, new Date());
  const result = await requestJson(`${ACTIVITIES_API_PATH}?${query.toString()}`);
  return parseResult(result, parseActivityPage);
}

/**
 * 오늘 한 일 가운데 가장 새것 몇 건을 가져옵니다. 주 화면의 최근 수행 판이 씁니다.
 * @returns {Promise<ApiResult<ActivityPage>>} 기록 목록과 오늘의 전체 건수
 */
export async function requestRecentActivities(): Promise<ApiResult<ActivityPage>> {
  const query = buildActivityQuery(DEFAULT_ACTIVITY_FILTERS, 0, new Date(), RECENT_ACTIVITY_COUNT);
  const result = await requestJson(`${ACTIVITIES_API_PATH}?${query.toString()}`);
  return parseResult(result, parseActivityPage);
}
