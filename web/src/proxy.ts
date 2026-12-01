/**
 * @file proxy.ts
 * @description 모든 요청이 처리되기 전에, 이 PC를 향한 요청인지 확인합니다(NF-08).
 * @module proxy
 *
 * 화면과 정적 파일은 Host만 확인합니다. API는 각 route가 같은 출처까지 다시 확인합니다
 * (common/server/localApi). 여기서는 가볍게 걸러 내기만 합니다.
 */

import { NextResponse, type NextRequest } from "next/server";

import { checkLocalRequest } from "@/common/server/loopbackGuard";
import type { ApiErrorBody } from "@/common/types/api";
import { getServerStrings } from "@/i18n/server";

/**
 * 이 PC의 이름으로 온 요청만 통과시킵니다.
 * @param {NextRequest} request - 들어온 요청
 * @returns {NextResponse} 통과 또는 403
 */
export function proxy(request: NextRequest): NextResponse {
  const check = checkLocalRequest(request.headers, { requireSameOrigin: false });
  if (!check.isAllowed) {
    const detail = getServerStrings().errors.forbiddenRequest;
    const body: ApiErrorBody = { error: { code: "forbidden_request", detail } };
    return NextResponse.json(body, { status: 403 });
  }
  return NextResponse.next();
}
