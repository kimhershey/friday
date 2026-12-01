/**
 * @file localApi.ts
 * @description API route를 감싸 권한 확인과 오류 처리를 한 곳에서 합니다.
 * @module common/server/localApi
 *
 * 권한은 화면뿐 아니라 API에서도 확인합니다. 로그인이 없으므로 "이 PC 안의 같은 출처에서 온 요청"이
 * 지금의 권한 기준이며(NF-08), 화면 토큰 확인은 P2에서 이 감싸개에 더합니다.
 */

import "server-only";

import { jsonError } from "@/common/server/apiResponse";
import { checkLocalRequest } from "@/common/server/loopbackGuard";
import { ServerConfigError } from "@/common/server/serverConfig";
import { getServerStrings } from "@/i18n/server";

type ApiHandler = (request: Request) => Promise<Response>;

/**
 * API 처리기를 감싸, 이 PC 밖이나 다른 출처의 요청을 막고 오류를 공통 모양으로 답합니다.
 * @param {ApiHandler} handler - 실제 일을 하는 처리기
 * @returns {ApiHandler} 권한 확인과 오류 처리가 붙은 처리기
 */
export function withLocalApi(handler: ApiHandler): ApiHandler {
  return async (request) => {
    const strings = getServerStrings();

    // 1) 이 PC 안의 같은 출처에서 온 요청인지 확인합니다.
    const check = checkLocalRequest(request.headers, { requireSameOrigin: true });
    if (!check.isAllowed) {
      return jsonError(403, "forbidden_request", strings.errors.forbiddenRequest);
    }

    // 2) 처리기를 부르고, 예상한 오류는 공통 모양으로 답합니다.
    try {
      return await handler(request);
    } catch (error) {
      if (error instanceof ServerConfigError) {
        // 값은 남기지 않고 어느 환경변수인지만 남깁니다.
        console.error(`[web] invalid configuration: ${error.variable}`);
        return jsonError(500, "config_invalid", strings.errors.configInvalid);
      }
      console.error("[web] unhandled API error", error instanceof Error ? error.name : "unknown");
      return jsonError(500, "internal_error", strings.errors.internal);
    }
  };
}
