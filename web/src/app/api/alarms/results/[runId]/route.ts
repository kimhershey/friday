/**
 * @file route.ts
 * @description DELETE /api/alarms/results/{번호} — 화면에 띄워 둔 결과 카드 하나를 닫습니다.
 * @module app/api/alarms/results/[runId]/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { requireUuid, withLocalApi } from "@/common/server/localApi";
import { dismissResult } from "@/features/notice/services/noticeServer";
import { getServerStrings } from "@/i18n/server";

type Context = RouteContext<"/api/alarms/results/[runId]">;

/**
 * 결과 카드의 "닫기" 단추를 백엔드에 전합니다. 수행 기록은 그대로 남습니다.
 * @returns {Promise<Response>} 내용 없는 답
 */
export const DELETE = withLocalApi<Context>(async (_request, context) => {
  const { runId } = await context.params;
  return backendResultToResponse(await dismissResult(requireUuid(runId)), getServerStrings());
});
