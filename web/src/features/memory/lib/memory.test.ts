/**
 * @file memory.test.ts
 * @description 기억 목록과 기억 설정을 읽는 것, 목록을 나누고 거르는 것, 날짜와 건수를 적는 것을 확인합니다.
 * @module features/memory/lib/memory.test
 */

import { describe, expect, it } from "vitest";

import {
  parseMemory,
  parseMemoryBoard,
  parseMemorySettings,
} from "@/features/memory/lib/memoryParse";
import {
  captionKind,
  filterMemories,
  formatCount,
  formatMonthDay,
  formatMonthDayClock,
  splitMemories,
} from "@/features/memory/lib/memoryView";
import type { MemoryItem } from "@/features/memory/types/memory";

const RAW_MEMORY = {
  id: "0b0f6f0e-6a55-4f0e-9a43-0d2f3f6f9a11",
  text: "대답은 결론부터 짧게 듣기를 좋아한다",
  source: "auto",
  trust: "auto",
  origin: null,
  created_at: "2026-11-28T09:30:00",
  updated_at: "2026-11-28T09:30:00",
};

/**
 * 테스트용 기억을 만듭니다.
 * @param {Partial<MemoryItem>} overrides - 바꿀 항목
 * @returns {MemoryItem} 기억
 */
function memory(overrides: Partial<MemoryItem>): MemoryItem {
  return {
    id: "id",
    text: "글",
    source: "auto",
    trust: "auto",
    origin: null,
    createdAt: "2026-11-28T09:30:00",
    ...overrides,
  };
}

describe("parseMemory", () => {
  it("reads a memory", () => {
    expect(parseMemory(RAW_MEMORY)).toEqual({
      id: RAW_MEMORY.id,
      text: RAW_MEMORY.text,
      source: "auto",
      trust: "auto",
      origin: null,
      createdAt: "2026-11-28T09:30:00",
    });
  });

  it("keeps the origin of a memory from external content", () => {
    const parsed = parseMemory({ ...RAW_MEMORY, trust: "untrusted", origin: "web_page" });

    expect(parsed?.origin).toBe("web_page");
  });

  it.each([
    ["an unknown trust", { ...RAW_MEMORY, trust: "verified" }],
    ["an unknown source", { ...RAW_MEMORY, source: "import" }],
    ["a missing text", { ...RAW_MEMORY, text: undefined }],
    ["a missing time", { ...RAW_MEMORY, created_at: 3 }],
    ["a non-object", "memory"],
  ])("refuses %s", (_name, data) => {
    expect(parseMemory(data)).toBeNull();
  });
});

describe("parseMemoryBoard", () => {
  it("reads the items and the counts", () => {
    const board = parseMemoryBoard({ items: [RAW_MEMORY], total: 1, pending: 0, max_count: 1000 });

    expect(board?.items).toHaveLength(1);
    expect(board?.total).toBe(1);
    expect(board?.maxCount).toBe(1000);
  });

  it("refuses the whole list when one item has another shape", () => {
    const data = { items: [RAW_MEMORY, { id: 1 }], total: 2, pending: 0, max_count: 1000 };

    expect(parseMemoryBoard(data)).toBeNull();
  });

  it("refuses a list without counts", () => {
    expect(parseMemoryBoard({ items: [] })).toBeNull();
  });
});

describe("parseMemorySettings", () => {
  it("reads both switches", () => {
    expect(parseMemorySettings({ auto_save: true, auto_use: false })).toEqual({
      autoSave: true,
      autoUse: false,
    });
  });

  it("refuses a missing switch", () => {
    expect(parseMemorySettings({ auto_save: true })).toBeNull();
  });
});

describe("splitMemories", () => {
  it("separates memories waiting for confirmation and keeps the order", () => {
    const items = [
      memory({ id: "a", trust: "untrusted" }),
      memory({ id: "b", trust: "trusted" }),
      memory({ id: "c", trust: "auto" }),
    ];

    const groups = splitMemories(items);

    expect(groups.listed.map((item) => item.id)).toEqual(["b", "c"]);
    expect(groups.pending.map((item) => item.id)).toEqual(["a"]);
  });
});

describe("filterMemories", () => {
  const items = [
    memory({ id: "a", text: "Chrome을 기본 브라우저로 쓴다", trust: "auto" }),
    memory({ id: "b", text: "고양이 이름은 보리다", trust: "trusted", source: "user" }),
    memory({ id: "c", text: "보리는 다섯 살이다", trust: "auto" }),
  ];

  it("returns everything without a filter or a query", () => {
    expect(filterMemories(items, "all", "  ")).toHaveLength(3);
  });

  it("filters by kind", () => {
    expect(filterMemories(items, "trusted", "").map((item) => item.id)).toEqual(["b"]);
    expect(filterMemories(items, "auto", "").map((item) => item.id)).toEqual(["a", "c"]);
  });

  it("finds text without regard to case", () => {
    expect(filterMemories(items, "all", "chrome").map((item) => item.id)).toEqual(["a"]);
  });

  it("applies the kind and the query together", () => {
    expect(filterMemories(items, "auto", "보리").map((item) => item.id)).toEqual(["c"]);
  });
});

describe("captionKind", () => {
  it("tells memories added by the user, confirmed ones, and automatic ones apart", () => {
    expect(captionKind(memory({ source: "user", trust: "trusted" }))).toBe("user");
    expect(captionKind(memory({ source: "auto", trust: "trusted" }))).toBe("trusted");
    expect(captionKind(memory({ source: "auto", trust: "auto" }))).toBe("auto");
  });
});

describe("formatting", () => {
  it("writes the month and the day", () => {
    expect(formatMonthDay("2026-11-28T09:30:00")).toBe("11-28");
    expect(formatMonthDay("2026-01-05T23:59:00")).toBe("01-05");
  });

  it("writes the month, the day, and the clock", () => {
    expect(formatMonthDayClock("2026-11-28T09:05:00")).toBe("11-28 09:05");
  });

  it("writes nothing for a time that cannot be read", () => {
    expect(formatMonthDay("soon")).toBe("");
    expect(formatMonthDayClock("soon")).toBe("");
  });

  it("groups digits of a count", () => {
    expect(formatCount(1000, "ko")).toBe("1,000");
    expect(formatCount(132, "en")).toBe("132");
  });
});
