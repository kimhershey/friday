/**
 * @file stopReport.test.ts
 * @description 멈춘 보고를 읽고 화면의 줄로 나누는 계산을 확인합니다.
 * @module features/chat/lib/stopReport.test
 */

import { describe, expect, it } from "vitest";

import { parseStopReport, stopReportLines } from "@/features/chat/lib/stopReport";

const REPORT = { done: ["기억하기"], failed: [], unfinished: [], skipped: ["기억 지우기"] };

describe("parseStopReport", () => {
  it("네 갈래가 모두 글의 목록이면 읽습니다", () => {
    expect(parseStopReport(REPORT)).toEqual(REPORT);
  });

  it("갈래가 빠졌거나 글이 아닌 것이 섞였으면 읽지 않습니다", () => {
    expect(parseStopReport({ ...REPORT, skipped: undefined })).toBeNull();
    expect(parseStopReport({ ...REPORT, done: ["기억하기", 3] })).toBeNull();
    expect(parseStopReport(null)).toBeNull();
  });
});

describe("stopReportLines", () => {
  it("비어 있는 갈래는 빼고 정한 순서로 놓습니다", () => {
    const report = { done: ["가"], failed: ["나"], unfinished: ["다"], skipped: ["라"] };

    expect(stopReportLines(report).map((line) => line.kind)).toEqual([
      "done",
      "failed",
      "unfinished",
      "skipped",
    ]);
    expect(stopReportLines(REPORT)).toEqual([
      { kind: "done", titles: ["기억하기"] },
      { kind: "skipped", titles: ["기억 지우기"] },
    ]);
  });
});
