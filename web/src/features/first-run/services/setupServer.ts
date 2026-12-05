/**
 * @file setupServer.ts
 * @description 웹 서버 쪽에서 백엔드의 첫 설정 API(IF-02)를 부릅니다.
 * @module features/first-run/services/setupServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";
import { parseSetupStatus } from "@/features/first-run/lib/setupParse";
import type { SetupStatus } from "@/features/first-run/types/setup";

const SETUP_PATH = "/setup";
/** 화면을 처음 그릴 때 첫 설정의 상태를 기다리는 시간(ms). 늦으면 주 화면을 그대로 엽니다. */
const FIRST_PAINT_TIMEOUT_MS = 1500;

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
 * 화면을 처음 그릴 때 첫 설정의 상태를 읽습니다. 첫 설정 화면을 열지 주 화면을 열지 고르는 데 씁니다.
 * @returns {Promise<SetupStatus | null>} 첫 설정의 상태. 백엔드에 닿지 못했거나 읽지 못했으면 null
 */
export async function readInitialSetup(): Promise<SetupStatus | null> {
  try {
    const result = await requestBackendJson("GET", SETUP_PATH, {
      timeoutMs: FIRST_PAINT_TIMEOUT_MS,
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
