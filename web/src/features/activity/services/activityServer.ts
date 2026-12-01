/**
 * @file activityServer.ts
 * @description 웹 서버 쪽에서 백엔드의 활동 기록 API(IF-02)를 부릅니다.
 * @module features/activity/services/activityServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const ACTIVITIES_PATH = "/activities";

/**
 * 조건에 맞는 활동 기록을 새것부터 묻습니다. 활동 기록은 읽기만 할 수 있습니다.
 * @param {URLSearchParams} query - 확인을 마친 질의
 * @returns {Promise<BackendResult>} 기록 목록과 전체 건수
 */
export function fetchActivities(query: URLSearchParams): Promise<BackendResult> {
  const queryText = query.toString();
  const path = queryText === "" ? ACTIVITIES_PATH : `${ACTIVITIES_PATH}?${queryText}`;
  return requestBackendJson("GET", path);
}
