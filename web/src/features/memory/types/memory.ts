/**
 * @file memory.ts
 * @description 기억 창(FW-02)이 쓰는 기억, 기억 설정, 목록 거르기의 타입입니다.
 * @module features/memory/types/memory
 */

/** 기억의 신뢰 구분. 백엔드(shared/domain/memories.py)와 같습니다. */
export const MEMORY_TRUSTS = ["auto", "trusted", "untrusted"] as const;

export type MemoryTrust = (typeof MEMORY_TRUSTS)[number];

/** 기억이 들어온 길: 대화에서 자동으로, 또는 사용자가 직접. */
export const MEMORY_SOURCES = ["auto", "user"] as const;

export type MemorySource = (typeof MEMORY_SOURCES)[number];

/** 기억 하나의 최대 글자 수. 백엔드와 같습니다. */
export const MAX_MEMORY_CHARACTERS = 200;

/** 기억 최대 건수로 정할 수 있는 범위. 백엔드(shared/domain/memories.py)와 같습니다. */
export const MEMORY_LIMIT_MIN = 10;
export const MEMORY_LIMIT_MAX = 1000;

export type MemoryItem = {
  id: string;
  text: string;
  source: MemorySource;
  trust: MemoryTrust;
  /** 외부 자료에서 나온 기억의 출처 코드(예: web_page). 없으면 null */
  origin: string | null;
  /** 넣은 시각(ISO 8601) */
  createdAt: string;
};

export type MemoryBoard = {
  /** 새로 넣은 것부터 놓인 기억 */
  items: MemoryItem[];
  /** 전체 건수 */
  total: number;
  /** 넣을 수 있는 최대 건수 */
  maxCount: number;
};

export type MemorySettings = {
  /** 대화에서 자동으로 기억하기 */
  autoSave: boolean;
  /** 기억을 대답에 쓰기 */
  autoUse: boolean;
  /** 넣을 수 있는 최대 건수 */
  maxCount: number;
};

/** 켜고 끄는 기억 설정의 이름. */
export type MemorySettingKey = "autoSave" | "autoUse";

/** 기억 목록 탭의 종류 거르기. */
export const MEMORY_FILTERS = ["all", "auto", "trusted"] as const;

export type MemoryFilter = (typeof MEMORY_FILTERS)[number];
