/**
 * @file backupClient.ts
 * @description 브라우저가 웹 서버(BFF)의 백업 API를 부릅니다.
 * @module features/settings/services/backupClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseBackupOverview } from "@/features/settings/lib/backup";
import type { BackupOverview, BackupSchedule } from "@/features/settings/types/backup";

const BACKUPS_API_PATH = "/api/backups";

/**
 * 백업의 지금 상태를 가져옵니다.
 * @returns {Promise<ApiResult<BackupOverview>>} 백업의 상태 또는 오류 코드
 */
export async function requestBackups(): Promise<ApiResult<BackupOverview>> {
  return parseResult(await requestJson(BACKUPS_API_PATH), parseBackupOverview);
}

/**
 * 지금 백업을 만들어 달라고 합니다.
 * @returns {Promise<ApiResult<BackupOverview>>} 요청한 뒤의 상태 또는 오류 코드
 */
export async function requestBackupNow(): Promise<ApiResult<BackupOverview>> {
  const init = { method: "POST" };
  return parseResult(await requestJson(BACKUPS_API_PATH, init), parseBackupOverview);
}

/**
 * 자동 백업의 주기를 바꿉니다.
 * @param {BackupSchedule} schedule - 새 주기
 * @returns {Promise<ApiResult<BackupOverview>>} 바꾼 뒤의 상태 또는 오류 코드
 */
export async function requestSaveBackupSchedule(
  schedule: BackupSchedule,
): Promise<ApiResult<BackupOverview>> {
  const init = { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ schedule }) };
  return parseResult(await requestJson(`${BACKUPS_API_PATH}/settings`, init), parseBackupOverview);
}
