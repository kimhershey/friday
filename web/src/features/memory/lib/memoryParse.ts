/**
 * @file memoryParse.ts
 * @description 웹 서버가 준 기억 목록과 기억 설정의 모양을 확인해 읽습니다.
 * @module features/memory/lib/memoryParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MEMORY_SOURCES,
  MEMORY_TRUSTS,
  type MemoryBoard,
  type MemoryItem,
  type MemorySettings,
  type MemorySource,
  type MemoryTrust,
} from "@/features/memory/types/memory";

/**
 * 값이 정해진 낱말 가운데 하나인지 확인합니다.
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 목록에 있으면 true
 */
function isOneOf<T extends string>(allowed: readonly T[], value: unknown): value is T {
  return allowed.some((item) => item === value);
}

/**
 * 기억 하나를 읽습니다.
 * @param {unknown} data - 기억의 JSON
 * @returns {MemoryItem | null} 읽은 기억. 모양이 다르면 null
 */
export function parseMemory(data: unknown): MemoryItem | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, text, created_at: createdAt } = data;
  if (typeof id !== "string" || typeof text !== "string" || typeof createdAt !== "string") {
    return null;
  }
  const source: unknown = data.source;
  const trust: unknown = data.trust;
  const hasKnownWords =
    isOneOf<MemorySource>(MEMORY_SOURCES, source) && isOneOf<MemoryTrust>(MEMORY_TRUSTS, trust);
  if (!hasKnownWords) {
    return null;
  }
  return {
    id,
    text,
    source,
    trust,
    origin: typeof data.origin === "string" ? data.origin : null,
    createdAt,
  };
}

/**
 * 기억 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 기억 목록의 JSON
 * @returns {MemoryBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseMemoryBoard(data: unknown): MemoryBoard | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const { total, max_count: maxCount } = data;
  if (typeof total !== "number" || typeof maxCount !== "number") {
    return null;
  }
  const items: MemoryItem[] = [];
  for (const entry of data.items) {
    const item = parseMemory(entry);
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return { items, total, maxCount };
}

/**
 * 기억 설정을 읽습니다.
 * @param {unknown} data - 기억 설정의 JSON
 * @returns {MemorySettings | null} 읽은 설정. 모양이 다르면 null
 */
export function parseMemorySettings(data: unknown): MemorySettings | null {
  if (!isRecord(data)) {
    return null;
  }
  const { auto_save: autoSave, auto_use: autoUse, max_count: maxCount } = data;
  if (typeof autoSave !== "boolean" || typeof autoUse !== "boolean") {
    return null;
  }
  if (typeof maxCount !== "number") {
    return null;
  }
  return { autoSave, autoUse, maxCount };
}
