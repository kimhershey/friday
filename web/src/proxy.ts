/**
 * @file proxy.ts
 * @description 모든 요청이 처리되기 전에, 이 PC를 향한 요청인지 확인합니다(NF-08).
 * @module proxy
 *
 * 화면과 정적 파일은 Host를 확인하고, 화면 토큰을 정했으면 프라이데이가 띄운 화면에서 온 요청인지도
 * 확인합니다(common/server/screenAccess). API는 각 route가 같은 출처까지 다시 확인합니다
 * (common/server/localApi).
 */

import { NextResponse, type NextRequest } from "next/server";

import { checkLocalRequest } from "@/common/server/loopbackGuard";
import { isFromFridayScreen } from "@/common/server/screenTokens";
import type { ApiErrorBody } from "@/common/types/api";
import { getServerStrings } from "@/i18n/server";

/**
 * 받지 않는 요청에 403으로 답합니다.
 * @param {string} code - 프로그램이 구분하는 오류 코드
 * @param {string} detail - 사람이 읽는 설명
 * @returns {NextResponse} 403 응답
 */
function forbidden(code: string, detail: string): NextResponse {
  const body: ApiErrorBody = { error: { code, detail } };
  return NextResponse.json(body, { status: 403 });
}

/**
 * 이 PC의 이름으로, 프라이데이가 띄운 화면에서 온 요청만 통과시킵니다.
 * @param {NextRequest} request - 들어온 요청
 * @returns {NextResponse} 통과 또는 403
 */
export function proxy(request: NextRequest): NextResponse {
  // 1) 요청이 향한 이름이 이 PC여야 합니다.
  const check = checkLocalRequest(request.headers, { requireSameOrigin: false });
  if (!check.isAllowed) {
    return forbidden("forbidden_request", getServerStrings().errors.forbiddenRequest);
  }

  // 2) 화면 토큰을 정했으면 프라이데이가 띄운 화면에서 온 요청이어야 합니다.
  if (!isFromFridayScreen(request)) {
    return forbidden("screen_token_required", getServerStrings().errors.screenTokenRequired);
  }
  return NextResponse.next();
}
