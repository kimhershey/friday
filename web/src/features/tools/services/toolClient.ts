/**
 * @file toolClient.ts
 * @description 브라우저가 웹 서버(BFF)의 도구 목록 API를 부릅니다.
 * @module features/tools/services/toolClient
 */

import { parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseTools } from "@/features/tools/lib/toolParse";
import type { BuiltinTool } from "@/features/tools/types/tool";

const TOOLS_API_PATH = "/api/tools";

/**
 * 등록된 내장 도구의 목록을 가져옵니다.
 * @returns {Promise<ApiResult<BuiltinTool[]>>} 도구의 목록 또는 오류 코드
 */
export async function requestTools(): Promise<ApiResult<BuiltinTool[]>> {
  return parseResult(await requestJson(TOOLS_API_PATH), parseTools);
}
