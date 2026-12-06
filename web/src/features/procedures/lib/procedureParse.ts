/**
 * @file procedureParse.ts
 * @description 백엔드가 준 저장한 절차의 목록을 읽습니다. 모양이 다른 값은 받지 않습니다.
 * @module features/procedures/lib/procedureParse
 */

import type { Procedure, ProcedureBoard } from "@/features/procedures/types/procedure";

/**
 * 저장한 절차 하나를 읽습니다.
 * @param {unknown} data - 절차의 JSON
 * @returns {Procedure | null} 읽은 절차. 모양이 다르면 null
 */
export function parseProcedure(data: unknown): Procedure | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  const { id, name, steps } = record;
  const lastRunAt = record.last_run_at;

  // 이름과 단계의 모양을 확인합니다.
  if (typeof id !== "string" || typeof name !== "string" || !Array.isArray(steps)) {
    return null;
  }
  const hasTextSteps = steps.every((step) => typeof step === "string");
  if (!hasTextSteps) {
    return null;
  }
  // 실행한 기록과 때의 모양을 확인합니다.
  const hasRunRecord =
    typeof record.run_count === "number" && (lastRunAt === null || typeof lastRunAt === "string");
  const hasMoments = typeof record.created_at === "string" && typeof record.updated_at === "string";
  if (!hasRunRecord || !hasMoments) {
    return null;
  }
  return {
    id,
    name,
    steps: steps as string[],
    runCount: record.run_count as number,
    lastRunAt: lastRunAt as string | null,
    createdAt: record.created_at as string,
    updatedAt: record.updated_at as string,
  };
}

/**
 * 저장한 절차의 목록을 읽습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {ProcedureBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseProcedureBoard(data: unknown): ProcedureBoard | null {
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const record = data as Record<string, unknown>;
  if (!Array.isArray(record.items) || typeof record.limit !== "number") {
    return null;
  }
  const items: Procedure[] = [];
  for (const raw of record.items) {
    const procedure = parseProcedure(raw);
    if (procedure === null) {
      return null;
    }
    items.push(procedure);
  }
  return { items, limit: record.limit };
}
