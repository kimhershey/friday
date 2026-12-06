/**
 * @file procedure.test.ts
 * @description 저장한 절차의 목록을 읽는 규칙과, 두 언어의 문구가 같은 자리에 값을 받는지 확인합니다.
 * @module features/procedures/lib/procedure.test
 */

import { describe, expect, it } from "vitest";

import { parseProcedure, parseProcedureBoard } from "@/features/procedures/lib/procedureParse";
import { en } from "@/i18n/locales/en";
import { ko } from "@/i18n/locales/ko";

const RAW = {
  id: "0b0f4c1e-6a55-4b53-9d4f-3f1f0f0f0f01",
  name: "퇴근 모드",
  steps: ["크롬을 닫는다", "PC를 잠근다"],
  run_count: 3,
  last_run_at: "2026-12-06T09:00:00Z",
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-02T09:00:00Z",
};

describe("parseProcedure", () => {
  it("reads a procedure in the backend's words", () => {
    expect(parseProcedure(RAW)).toEqual({
      id: RAW.id,
      name: "퇴근 모드",
      steps: ["크롬을 닫는다", "PC를 잠근다"],
      runCount: 3,
      lastRunAt: "2026-12-06T09:00:00Z",
      createdAt: "2026-12-01T09:00:00Z",
      updatedAt: "2026-12-02T09:00:00Z",
    });
  });

  it("reads a procedure that has never run", () => {
    expect(parseProcedure({ ...RAW, run_count: 0, last_run_at: null })?.lastRunAt).toBeNull();
  });

  it("does not accept another shape", () => {
    expect(parseProcedure(null)).toBeNull();
    expect(parseProcedure({ ...RAW, name: 3 })).toBeNull();
    expect(parseProcedure({ ...RAW, steps: ["하나", 2] })).toBeNull();
    expect(parseProcedure({ ...RAW, steps: "하나" })).toBeNull();
    expect(parseProcedure({ ...RAW, run_count: "3" })).toBeNull();
    expect(parseProcedure({ ...RAW, last_run_at: 0 })).toBeNull();
    expect(parseProcedure({ ...RAW, updated_at: undefined })).toBeNull();
  });
});

describe("parseProcedureBoard", () => {
  it("reads the list and the limit", () => {
    const board = parseProcedureBoard({ items: [RAW], limit: 50 });

    expect(board?.items.map((item) => item.name)).toEqual(["퇴근 모드"]);
    expect(board?.limit).toBe(50);
  });

  it("does not accept a list with a broken procedure", () => {
    expect(parseProcedureBoard({ items: [RAW, { ...RAW, id: 7 }], limit: 50 })).toBeNull();
    expect(parseProcedureBoard({ items: [RAW] })).toBeNull();
    expect(parseProcedureBoard([])).toBeNull();
  });
});

describe("procedure strings", () => {
  /** 문구에 든 자리 이름(`{name}`)을 차례대로 뽑습니다. */
  const slotsOf = (text: string): string[] => (text.match(/\{[a-z]+\}/g) ?? []).sort();

  it("take the same values in both languages", () => {
    const korean = ko.jobs.procedures;
    const english = en.jobs.procedures;
    const keys = ["lastRun", "summaryLine", "stepCount", "stepsLabel", "runCommand", "hint"] as const;

    for (const key of keys) {
      expect(slotsOf(english[key])).toEqual(slotsOf(korean[key]));
    }
    expect(slotsOf(en.jobs.tabs.procedures)).toEqual(slotsOf(ko.jobs.tabs.procedures));
  });

  it("put the name into the typed command", () => {
    expect(ko.jobs.procedures.runCommand).toContain("{name}");
  });
});
