/**
 * @file toolServer.ts
 * @description 웹 서버 쪽에서 백엔드의 도구 목록 API(IF-02)를 부릅니다.
 * @module features/tools/services/toolServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const TOOLS_PATH = "/tools";

/**
 * 등록된 내장 도구의 목록을 묻습니다.
 * @returns {Promise<BackendResult>} 도구의 목록(등록한 순서대로)
 */
export function fetchTools(): Promise<BackendResult> {
  return requestBackendJson("GET", TOOLS_PATH);
}
