/**
 * @file route.ts
 * @description PUT /api/backups/settings — 자동 백업의 주기를 바꿉니다. 설정 창의 백업 탭이 부릅니다.
 * @module app/api/backups/settings/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { InvalidRequestError, readJsonObject, withLocalApi } from "@/common/server/localApi";
import { sanitizeBackupSettings } from "@/features/settings/lib/backup";
import { saveBackupSettings } from "@/features/settings/services/backupServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 자동 백업의 주기를 바꿉니다. 아는 주기만 백엔드로 넘기고, 값은 백엔드가 다시 확인합니다.
 * @returns {Promise<Response>} 바꾼 뒤의 상태
 */
export const PUT = withLocalApi(async (request) => {
  const settings = sanitizeBackupSettings(await readJsonObject(request));
  if (settings === null) {
    throw new InvalidRequestError();
  }
  return backendResultToResponse(await saveBackupSettings(settings), getServerStrings());
});
