/**
 * @file systemStatusClient.ts
 * @description 브라우저가 웹 서버(BFF)에 구성 요소의 상태를 묻습니다.
 * @module features/hud/services/systemStatusClient
 */

import { parseSystemStatus } from "@/features/hud/lib/systemStatus";
import type { SystemStatus } from "@/features/hud/types/systemStatus";

const SYSTEM_STATUS_API_PATH = "/api/health";

/**
 * 상태 API(/api/health)로 구성 요소별 상태를 가져옵니다.
 * @param {AbortSignal} [signal] - 요청을 취소할 신호
 * @returns {Promise<SystemStatus | null>} 구성 요소별 상태. 가져오지 못하면 null
 */
export async function requestSystemStatus(signal?: AbortSignal): Promise<SystemStatus | null> {
  // 1) 웹 서버에 묻습니다. 통신 오류는 null로 알립니다.
  let response: Response;
  try {
    response = await fetch(SYSTEM_STATUS_API_PATH, { cache: "no-store", signal });
  } catch {
    return null;
  }
  if (!response.ok) {
    return null;
  }

  // 2) 답의 모양을 확인합니다.
  try {
    return parseSystemStatus(await response.json());
  } catch {
    return null;
  }
}
