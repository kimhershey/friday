/**
 * @file workElapsed.test.ts
 * @description 수행하는 일의 지난 시간을 세는 계산을 확인합니다.
 * @module features/voice-status/lib/workElapsed.test
 */

import { describe, expect, it } from "vitest";

import {
  WORK_ELAPSED_AFTER_SECONDS,
  elapsedSeconds,
  isElapsedShown,
} from "@/features/voice-status/lib/workElapsed";

const STARTED_AT = "2026-12-01T06:30:00Z";
const STARTED_MS = Date.parse(STARTED_AT);

describe("elapsedSeconds", () => {
  it("지난 시간을 초로 내려서 센다", () => {
    expect(elapsedSeconds(STARTED_AT, STARTED_MS + 7900)).toBe(7);
    expect(elapsedSeconds(STARTED_AT, STARTED_MS)).toBe(0);
  });

  it("시계가 어긋나 시작이 지금보다 뒤이거나 시각을 읽지 못하면 0이다", () => {
    expect(elapsedSeconds(STARTED_AT, STARTED_MS - 3000)).toBe(0);
    expect(elapsedSeconds("어제", STARTED_MS)).toBe(0);
  });
});

describe("isElapsedShown", () => {
  it("정한 시간이 지난 뒤부터 지난 시간을 적는다", () => {
    expect(isElapsedShown(WORK_ELAPSED_AFTER_SECONDS - 1)).toBe(false);
    expect(isElapsedShown(WORK_ELAPSED_AFTER_SECONDS)).toBe(true);
  });
});
