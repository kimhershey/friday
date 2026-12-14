/**
 * @file setupServer.ts
 * @description 웹 서버 쪽에서 백엔드의 첫 설정 API(IF-02)를 부릅니다.
 * @module features/first-run/services/setupServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import { parseSetupCompletion, parseSetupStatus } from "@/features/first-run/lib/setupParse";
import type { SetupStatus } from "@/features/first-run/types/setup";

const SETUP_PATH = "/setup";
const COMPLETION_PATH = `${SETUP_PATH}/completion`;
/** 화면을 처음 그릴 때 첫 설정을 마쳤는지의 답을 기다리는 시간(ms). 늦으면 주 화면을 그대로 엽니다. */
const FIRST_PAINT_TIMEOUT_MS = 1500;
/**
 * 첫 설정 화면을 그릴 때 이 PC의 점검을 기다리는 시간(ms).
 * 음성 서버가 떠 있지 않으면 점검이 2초 넘게 걸리므로(Windows) 넉넉히 둡니다.
 */
const SETUP_SCREEN_TIMEOUT_MS = 6000;

/**
 * 첫 설정의 상태를 묻습니다.
 * @returns {Promise<BackendResult>} 마쳤는지, 이 PC의 점검, 모델의 상태
 */
export function fetchSetup(): Promise<BackendResult> {
  return requestBackendJson("GET", SETUP_PATH);
}

/**
 * 첫 설정을 마쳤다고 적어 달라고 합니다.
 * @returns {Promise<BackendResult>} 적은 뒤의 상태
 */
export function completeSetup(): Promise<BackendResult> {
  return requestBackendJson("POST", `${SETUP_PATH}/complete`);
}

/**
 * 화면을 처음 그릴 때 첫 설정을 마쳤는지 읽습니다. 이 PC의 점검을 기다리지 않아 곧바로 답이 옵니다.
 * @returns {Promise<boolean | null>} 마쳤으면 true, 아직이면 false. 백엔드에 닿지 못했거나 읽지 못했으면 null
 */
async function readIsSetupCompleted(): Promise<boolean | null> {
  const result = await requestBackendJson("GET", COMPLETION_PATH, {
    timeoutMs: FIRST_PAINT_TIMEOUT_MS,
  });
  if (result.kind !== "ok") {
    return null;
  }
  const completion = parseSetupCompletion(result.data);
  if (completion === null) {
    return null;
  }
  return completion.completedAt !== null;
}

/**
 * 화면을 처음 그릴 때, 아직 마치지 않은 첫 설정의 상태를 읽습니다. 첫 설정 화면을 열지 주 화면을 열지 고르는 데 씁니다.
 * 마쳤는지를 먼저 가볍게 묻고, 마치지 않았을 때에만 이 PC의 점검까지 읽습니다.
 * @returns {Promise<SetupStatus | null>} 첫 설정의 상태. 이미 마쳤거나, 백엔드에 닿지 못했거나 읽지 못했으면 null
 */
export async function readInitialSetup(): Promise<SetupStatus | null> {
  try {
    // 1) 마쳤는지만 먼저 묻습니다. 마쳤거나 알 수 없으면 주 화면을 그대로 엽니다.
    const isCompleted = await readIsSetupCompleted();
    if (isCompleted !== false) {
      return null;
    }

    // 2) 첫 설정 화면에 보일 점검을 읽습니다. 점검이 늦어도 첫 설정을 건너뛰지 않게 넉넉히 기다립니다.
    const result = await requestBackendJson("GET", SETUP_PATH, {
      timeoutMs: SETUP_SCREEN_TIMEOUT_MS,
    });
    if (result.kind !== "ok") {
      return null;
    }
    return parseSetupStatus(result.data);
  } catch {
    // 연결 설정이 틀렸을 때: 주 화면을 그대로 열고, 오류는 시스템 판이 알립니다.
    return null;
  }
}
