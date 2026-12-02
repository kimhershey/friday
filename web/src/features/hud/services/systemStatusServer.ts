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
const BACKEND_OVERVIEW_PATH = "/system/overview";

/**
 * 백엔드의 준비 상태와 시스템 개요를 물어 시스템 판의 상태를 돌려줍니다. 백엔드가 내려가 있어도 답합니다.
 * @returns {Promise<SystemStatus>} 운영 모드, GPU 메모리, 대화 모델, 인터넷, 구성 요소별 상태
 * @throws {ServerConfigError} 백엔드 연결 설정이 올바르지 않을 때
 */
export async function fetchSystemStatus(): Promise<SystemStatus> {
  // 두 가지를 함께 묻습니다. 하나가 실패해도 다른 하나는 그대로 보입니다.
  const [readiness, overview] = await Promise.all([
    getBackendJson(BACKEND_READINESS_PATH),
    getBackendJson(BACKEND_OVERVIEW_PATH),
  ]);
  return buildSystemStatus(readiness, overview, new Date());
}
