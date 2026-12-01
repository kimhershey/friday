/**
 * @file systemStatusServer.ts
 * @description 웹 서버 쪽에서 백엔드에 상태를 물어 시스템 판의 상태를 만듭니다.
 * @module features/hud/services/systemStatusServer
 */

import "server-only";

import { getBackendJson } from "@/common/server/backendClient";
import { buildSystemStatus } from "@/features/hud/lib/systemStatus";
import type { SystemStatus } from "@/features/hud/types/systemStatus";

const BACKEND_READINESS_PATH = "/health/ready";

/**
 * 백엔드의 준비 상태를 물어 구성 요소별 상태를 돌려줍니다. 백엔드가 내려가 있어도 답합니다.
 * @returns {Promise<SystemStatus>} 구성 요소별 상태
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function fetchSystemStatus(): Promise<SystemStatus> {
  const result = await getBackendJson(BACKEND_READINESS_PATH);
  return buildSystemStatus(result, new Date());
}
