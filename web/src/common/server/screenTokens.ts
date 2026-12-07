/**
 * @file screenTokens.ts
 * @description 화면 토큰을 환경변수에서 읽고, 요청을 화면 토큰으로 확인합니다(NF-08).
 * @module common/server/screenTokens
 *
 * 토큰은 작업 실행기가 뜰 때마다 만들어 웹 서버의 환경변수로 줍니다. 값은 로그와 응답에 넣지 않습니다.
 */

import "server-only";

import { readEnv } from "@/common/server/env";
import { isScreenRequestAllowed, type ScreenTokens } from "@/common/server/screenAccess";

const MAIN_TOKEN_VARIABLE = "FRIDAY_SCREEN_ACCESS_MAIN_TOKEN";
const OVERLAY_TOKEN_VARIABLE = "FRIDAY_SCREEN_ACCESS_OVERLAY_TOKEN";

/**
 * 화면마다의 토큰을 읽습니다.
 * @returns {ScreenTokens | null} 화면 토큰. 둘 다 정하지 않았으면 null(확인하지 않음)
 */
export function readScreenTokens(): ScreenTokens | null {
  const main = readEnv(MAIN_TOKEN_VARIABLE);
  const overlay = readEnv(OVERLAY_TOKEN_VARIABLE);
  if (main === undefined && overlay === undefined) {
    return null;
  }
  // 하나만 정했으면 정하지 않은 쪽은 어떤 값과도 맞지 않습니다.
  return { main: main ?? "", overlay: overlay ?? "" };
}

/**
 * 요청이 프라이데이가 띄운 화면에서 온 것인지 확인합니다.
 * @param {Request} request - 들어온 요청
 * @returns {boolean} 받아도 되면 true
 */
export function isFromFridayScreen(request: Request): boolean {
  const screenRequest = {
    method: request.method,
    pathname: new URL(request.url).pathname,
    cookieHeader: request.headers.get("cookie"),
  };
  return isScreenRequestAllowed(screenRequest, readScreenTokens());
}
