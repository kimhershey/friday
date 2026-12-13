/**
 * @file route.ts
 * @description GET /api/screen-session — 호스트 에이전트가 띄운 창이 화면 토큰을 내고 쿠키를 받은 뒤 화면으로 넘어갑니다(NF-08).
 * @module app/api/screen-session/route
 *
 * 창을 열 때 한 번만 부릅니다. 토큰이 맞으면 그 화면의 쿠키를 심고 화면의 주소로 보냅니다.
 * 화면 토큰을 정하지 않았으면(개발할 때) 쿠키 없이 화면으로 보냅니다.
 */

import { NextResponse } from "next/server";

import { PANEL_ID_PARAM, SCREEN_VIEW_PARAM } from "@/common/lib/screenView";
import { jsonError } from "@/common/server/apiResponse";
import { InvalidRequestError, withLocalApi } from "@/common/server/localApi";
import {
  SCREEN_COOKIES,
  isScreenKind,
  matchesToken,
  screenPathOf,
} from "@/common/server/screenAccess";
import { readScreenTokens } from "@/common/server/screenTokens";
import { getServerStrings } from "@/i18n/server";

const SEE_OTHER_STATUS = 303;

/**
 * 화면 토큰을 확인하고 그 화면으로 보냅니다.
 * @param {Request} request - 화면의 종류(screen), 토큰(token), 창이 고른 보기(view)와 판의 이름(id)을 담은 요청
 * @returns {Promise<Response>} 화면의 주소로 보내는 응답. 토큰이 맞지 않으면 403
 */
export const GET = withLocalApi(async (request: Request): Promise<Response> => {
  // 1) 어느 화면인지 읽습니다.
  const url = new URL(request.url);
  const screen = url.searchParams.get("screen");
  if (!isScreenKind(screen)) {
    throw new InvalidRequestError();
  }
  // 요청을 받은 주소(Host)를 그대로 써서 같은 출처의 화면으로 보냅니다. 창이 고른 보기는 그 화면에 있는 것만 싣습니다.
  const host = request.headers.get("host") ?? url.host;
  const path = screenPathOf(
    screen,
    url.searchParams.get(SCREEN_VIEW_PARAM),
    url.searchParams.get(PANEL_ID_PARAM),
  );
  const response = NextResponse.redirect(new URL(path, `http://${host}`), SEE_OTHER_STATUS);
  response.headers.set("Cache-Control", "no-store");
  response.headers.set("Referrer-Policy", "no-referrer");

  // 2) 화면 토큰을 정하지 않았으면 확인할 것이 없습니다.
  const tokens = readScreenTokens();
  if (tokens === null) {
    return response;
  }

  // 3) 토큰이 맞으면 그 화면의 쿠키를 심습니다. 스크립트가 읽지 못하고 다른 사이트의 요청에는 실리지 않습니다.
  const token = url.searchParams.get("token") ?? undefined;
  if (!matchesToken(token, tokens[screen])) {
    const strings = getServerStrings();
    return jsonError(403, "screen_token_required", strings.errors.screenTokenRequired);
  }
  response.cookies.set({
    name: SCREEN_COOKIES[screen],
    value: tokens[screen],
    httpOnly: true,
    sameSite: "strict",
    path: "/",
  });
  return response;
});
