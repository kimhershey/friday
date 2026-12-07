/**
 * @file procedureClient.ts
 * @description 브라우저가 웹 서버(BFF)의 저장한 절차 API를 부릅니다.
 * @module features/procedures/services/procedureClient
 */

import { discardValue, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import { parseProcedureBoard } from "@/features/procedures/lib/procedureParse";
import type { ProcedureBoard } from "@/features/procedures/types/procedure";

const PROCEDURES_API_PATH = "/api/procedures";

/**
 * 저장한 절차의 목록을 가져옵니다.
 * @returns {Promise<ApiResult<ProcedureBoard>>} 절차의 목록 또는 오류 코드
 */
export async function requestProcedures(): Promise<ApiResult<ProcedureBoard>> {
  return parseResult(await requestJson(PROCEDURES_API_PATH), parseProcedureBoard);
}

/**
 * 저장한 절차를 지웁니다.
 * @param {string} procedureId - 절차 번호
 * @returns {Promise<ApiResult<null>>} 성공 또는 오류 코드
 */
export async function requestDeleteProcedure(procedureId: string): Promise<ApiResult<null>> {
  const path = `${PROCEDURES_API_PATH}/${encodeURIComponent(procedureId)}`;
  return discardValue(await requestJson(path, { method: "DELETE" }));
}
