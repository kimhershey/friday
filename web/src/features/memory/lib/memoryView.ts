/**
 * @file memoryView.ts
 * @description 기억 창이 보여 줄 목록을 나누고 거르며, 날짜와 건수를 적습니다.
 * @module features/memory/lib/memoryView
 */

import {
  MEMORY_LIMIT_MAX,
  MEMORY_LIMIT_MIN,
  type MemoryFilter,
  type MemoryItem,
} from "@/features/memory/types/memory";

export type MemoryGroups = {
  /** 대답에 쓰는 기억(자동, 신뢰) */
  listed: MemoryItem[];
  /** 사용자의 확인을 기다리는 기억(신뢰 안 함) */
  pending: MemoryItem[];
};

/** 기억 목록의 줄에 붙는 설명의 종류. */
export type MemoryCaptionKind = "auto" | "trusted" | "user";

/**
 * 기억을 대답에 쓰는 것과 확인을 기다리는 것으로 나눕니다. 순서는 그대로 둡니다.
 * @param {readonly MemoryItem[]} items - 기억 전체
 * @returns {MemoryGroups} 두 묶음
 */
export function splitMemories(items: readonly MemoryItem[]): MemoryGroups {
  const groups: MemoryGroups = { listed: [], pending: [] };
  for (const item of items) {
    if (item.trust === "untrusted") {
      groups.pending.push(item);
    } else {
      groups.listed.push(item);
    }
  }
  return groups;
}

/**
 * 기억 목록을 종류와 찾는 말로 거릅니다. 찾는 말은 대소문자를 가리지 않습니다.
 * @param {readonly MemoryItem[]} items - 대답에 쓰는 기억
 * @param {MemoryFilter} filter - 종류(전체, 자동, 신뢰)
 * @param {string} query - 찾는 말. 비어 있으면 거르지 않습니다.
 * @returns {MemoryItem[]} 걸러 낸 기억
 */
export function filterMemories(
  items: readonly MemoryItem[],
  filter: MemoryFilter,
  query: string,
): MemoryItem[] {
  const needle = query.trim().toLowerCase();
  return items.filter((item) => {
    const isKindMatch = filter === "all" || item.trust === filter;
    const isTextMatch = needle === "" || item.text.toLowerCase().includes(needle);
    return isKindMatch && isTextMatch;
  });
}

/**
 * 기억 한 줄에 붙일 설명의 종류를 정합니다.
 * @param {MemoryItem} item - 기억
 * @returns {MemoryCaptionKind} 직접 넣음, 신뢰, 자동 가운데 하나
 */
export function captionKind(item: MemoryItem): MemoryCaptionKind {
  if (item.source === "user") {
    return "user";
  }
  if (item.trust === "trusted") {
    return "trusted";
  }
  return "auto";
}

/**
 * 시각에서 달과 날을 "11-28" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @returns {string} 달과 날. 읽을 수 없는 시각이면 빈 글
 */
export function formatMonthDay(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${month}-${day}`;
}

/**
 * 시각을 "11-28 14:05" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @returns {string} 달, 날, 시, 분. 읽을 수 없는 시각이면 빈 글
 */
export function formatMonthDayClock(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${formatMonthDay(isoTime)} ${hours}:${minutes}`;
}

/**
 * 건수를 표시 언어의 자릿수 구분에 맞춰 적습니다(예: 1,000).
 * @param {number} count - 건수
 * @param {string} locale - 표시 언어
 * @returns {string} 자릿수를 나눈 숫자
 */
export function formatCount(count: number, locale: string): string {
  return new Intl.NumberFormat(locale).format(count);
}

/**
 * 최대 건수 칸에 적은 글을 숫자로 읽습니다.
 * @param {string} text - 칸에 적은 글
 * @returns {number | null} 범위 안의 정수. 숫자가 아니거나 범위를 벗어나면 null
 */
export function parseLimitInput(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d+$/.test(trimmed)) {
    return null;
  }
  const value = Number(trimmed);
  if (value < MEMORY_LIMIT_MIN || value > MEMORY_LIMIT_MAX) {
    return null;
  }
  return value;
}

/**
 * 최대 건수를 이 값으로 바꾸면 버려질 기억의 건수를 셉니다.
 * @param {number} total - 지금 저장된 건수
 * @param {number} limit - 새 최대 건수
 * @returns {number} 버려질 건수. 넘지 않으면 0
 */
export function countOverLimit(total: number, limit: number): number {
  return Math.max(0, total - limit);
}
