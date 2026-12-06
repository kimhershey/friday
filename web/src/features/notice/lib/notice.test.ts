/**
 * @file notice.test.ts
 * @description 알림 판이 상태 스트림의 목록을 읽고 시각을 적는 계산을 확인합니다.
 * @module features/notice/lib/notice.test
 */

import { describe, expect, it } from "vitest";

import { parseResults, parseRinging, parseSpeechOutput } from "@/features/notice/lib/noticeParse";
import { formatClock } from "@/features/notice/lib/noticeView";

const RINGING = {
  id: "7f0c9f0e-5a3e-4c58-9a8c-0e6d6a1f2b11",
  kind: "reminder",
  title: "택배 보내기",
  expected_at: "2026-12-03T07:00:00Z",
  ringing_since: "2026-12-03T07:00:02Z",
};

const RESULT = {
  id: "0b0f6f51-2f1f-4f0e-8a56-0d6b8a2f9c22",
  kind: "command",
  title: "아침 뉴스 요약",
  status: "succeeded",
  summary: "오늘은 눈 소식이 가장 큰 뉴스예요.",
  finished_at: "2026-12-03T22:00:52Z",
};

describe("parseRinging", () => {
  it("울리는 알람과 알림을 받은 순서대로 읽는다", () => {
    const alarm = { ...RINGING, id: "a", kind: "alarm", title: "기상" };

    expect(parseRinging({ items: [RINGING, alarm] })).toEqual([
      {
        id: RINGING.id,
        kind: "reminder",
        title: "택배 보내기",
        expectedAt: "2026-12-03T07:00:00Z",
      },
      { id: "a", kind: "alarm", title: "기상", expectedAt: "2026-12-03T07:00:00Z" },
    ]);
    expect(parseRinging({ items: [] })).toEqual([]);
  });

  it("모양이 다른 항목이 하나라도 있으면 전체를 받지 않는다", () => {
    const wrongKind = { ...RINGING, kind: "command" };
    const wrongTime = { ...RINGING, expected_at: "곧" };

    expect(parseRinging({ items: [RINGING, wrongKind] })).toBeNull();
    expect(parseRinging({ items: [wrongTime] })).toBeNull();
    expect(parseRinging({ items: [{ ...RINGING, title: 3 }] })).toBeNull();
    expect(parseRinging({})).toBeNull();
    expect(parseRinging(null)).toBeNull();
  });
});

describe("parseSpeechOutput", () => {
  it("음성을 만들지 못하고 있는지를 읽는다", () => {
    expect(parseSpeechOutput({ is_failing: true })).toBe(true);
    expect(parseSpeechOutput({ is_failing: false })).toBe(false);
  });

  it("모양이 다르면 받지 않는다", () => {
    expect(parseSpeechOutput({ is_failing: "yes" })).toBeNull();
    expect(parseSpeechOutput({})).toBeNull();
    expect(parseSpeechOutput(null)).toBeNull();
  });
});

describe("parseResults", () => {
  it("예약을 수행한 결과를 읽는다", () => {
    const failed = { ...RESULT, id: "b", kind: "power", status: "failed", summary: "끄지 못했어요." };

    expect(parseResults({ items: [RESULT, failed] })).toEqual([
      {
        id: RESULT.id,
        kind: "command",
        title: "아침 뉴스 요약",
        status: "succeeded",
        summary: "오늘은 눈 소식이 가장 큰 뉴스예요.",
        finishedAt: "2026-12-03T22:00:52Z",
      },
      {
        id: "b",
        kind: "power",
        title: "아침 뉴스 요약",
        status: "failed",
        summary: "끄지 못했어요.",
        finishedAt: "2026-12-03T22:00:52Z",
      },
    ]);
  });

  it("모르는 상태나 종류는 받지 않는다", () => {
    expect(parseResults({ items: [{ ...RESULT, status: "running" }] })).toBeNull();
    expect(parseResults({ items: [{ ...RESULT, kind: "alarm" }] })).toBeNull();
    expect(parseResults({ items: [{ ...RESULT, finished_at: null }] })).toBeNull();
    expect(parseResults({ items: "없음" })).toBeNull();
  });
});

describe("formatClock", () => {
  it("시와 분을 두 자리씩 적는다", () => {
    const local = new Date(2026, 11, 3, 7, 5).toISOString();

    expect(formatClock(local, "ko")).toBe("07:05");
    expect(formatClock("곧", "ko")).toBe("");
  });
});
