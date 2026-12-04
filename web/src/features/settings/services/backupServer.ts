/**
 * @file backupServer.ts
 * @description 웹 서버 쪽에서 백엔드의 백업 API(IF-02)를 부릅니다.
 * @module features/settings/services/backupServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import type { BackupSchedule } from "@/features/settings/types/backup";

const BACKUPS_PATH = "/backups";

/**
 * 백업의 지금 상태를 묻습니다.
 * @returns {Promise<BackendResult>} 마지막 백업, 주기, 백업 파일들
 */
export function fetchBackups(): Promise<BackendResult> {
  return requestBackendJson("GET", BACKUPS_PATH);
}

/**
 * 백업 작업을 큐에 넣어 달라고 합니다. 만드는 일은 작업 실행기가 합니다.
 * @returns {Promise<BackendResult>} 넣은 뒤의 상태
 */
export function startBackup(): Promise<BackendResult> {
  return requestBackendJson("POST", BACKUPS_PATH);
}

/**
 * 자동 백업의 주기를 바꿉니다.
 * @param {{ schedule: BackupSchedule }} settings - 걸러 낸 새 주기
 * @returns {Promise<BackendResult>} 바꾼 뒤의 상태
 */
export function saveBackupSettings(settings: { schedule: BackupSchedule }): Promise<BackendResult> {
  return requestBackendJson("PUT", `${BACKUPS_PATH}/settings`, { body: settings });
}
