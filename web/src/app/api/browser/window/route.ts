/**
 * @file route.ts
 * @description POST /api/browser/window — 프라이데이의 Chrome 창을 띄웁니다. 설정 창의 시스템 탭이 부릅니다(WB-06).
 * @module app/api/browser/window/route
 */

import { backendResultToResponse } from "@/common/server/apiResponse";
import { withLocalApi } from "@/common/server/localApi";
import { showBrowserWindow } from "@/features/settings/services/browserWindowServer";
import { getServerStrings } from "@/i18n/server";

/**
 * 프라이데이의 Chrome 창을 띄웁니다. 사용자는 그 창에서 사이트에 직접 로그인해 둡니다.
 * @returns {Promise<Response>} 띄웠으면 내용 없는 답
 */
export const POST = withLocalApi(async () => {
  return backendResultToResponse(await showBrowserWindow(), getServerStrings());
});
