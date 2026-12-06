/**
 * @file procedureServer.ts
 * @description 웹 서버 쪽에서 백엔드의 저장한 절차 API(IF-02)를 부릅니다.
 * @module features/procedures/services/procedureServer
 */

import "server-only";

import { requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult } from "@/common/types/backend";

const PROCEDURES_PATH = "/procedures";

/**
 * 저장한 절차의 목록을 묻습니다.
 * @returns {Promise<BackendResult>} 절차와 저장할 수 있는 수
 */
export function fetchProcedures(): Promise<BackendResult> {
  return requestBackendJson("GET", PROCEDURES_PATH);
}

/**
 * 저장한 절차를 지웁니다. 있는 절차인지는 백엔드가 확인합니다.
 * @param {string} procedureId - 확인된 절차 번호
 * @returns {Promise<BackendResult>} 내용 없는 성공 또는 오류
 */
export function deleteProcedure(procedureId: string): Promise<BackendResult> {
  return requestBackendJson("DELETE", `${PROCEDURES_PATH}/${procedureId}`);
}
