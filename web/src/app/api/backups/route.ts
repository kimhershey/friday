/**
 * @file route.ts
 * @description GET /api/backups — 백업의 지금 상태를 알립니다. POST — 지금 백업을 만들어 달라고 합니다. 설정 창의 백업 탭이 부릅니다.
 * @module app/api/backups/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { fetchBackups, startBackup } from "@/features/settings/services/backupServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 마지막 백업, 자동 백업의 주기, 백업 파일들을 답합니다.
 * @returns {Promise<Response>} 백업의 상태
 */
export const GET = withLocalApi(async () => {
  return backendResultToResponse(await fetchBackups(), getServerStrings());
});

/**
 * 백업 작업을 큐에 넣습니다. 만드는 일은 작업 실행기가 합니다.
 * @returns {Promise<Response>} 넣은 뒤의 상태
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await startBackup(), getServerStrings());
});
