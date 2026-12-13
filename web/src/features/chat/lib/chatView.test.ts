/**
 * @file chatView.test.ts
 * @description 대화 판의 시각 표기와 맨 아래 판정을 확인합니다.
 * @module features/chat/lib/chatView.test
 */

import { describe, expect, it } from "vitest";

import { formatMessageTime, isNearBottom } from "@/features/chat/lib/chatView";

const SEOUL = "Asia/Seoul";
// 서울 시각으로 2026-12-13 20:30
const NOW = new Date("2026-12-13T11:30:00Z");

describe("formatMessageTime", () => {
  it("오늘의 메시지는 시각만 적는다", () => {
    expect(formatMessageTime("2026-12-13T05:05:00Z", "ko", NOW, SEOUL)).toBe("14:05");
  });

  it("다른 날의 메시지에는 날짜를 붙인다", () => {
    expect(formatMessageTime("2026-12-12T05:05:00Z", "ko", NOW, SEOUL)).toBe("12월 12일 14:05");
    expect(formatMessageTime("2026-12-12T05:05:00Z", "en", NOW, SEOUL)).toBe("Dec 12, 14:05");
  });

  it("날짜는 UTC가 아니라 그 시간대의 날로 가린다", () => {
    // UTC로는 12일이지만 서울에서는 13일 새벽이다.
    expect(formatMessageTime("2026-12-12T16:10:00Z", "ko", NOW, SEOUL)).toBe("01:10");
  });

  it("해가 다르면 연도도 붙인다", () => {
    expect(formatMessageTime("2025-12-31T05:05:00Z", "ko", NOW, SEOUL)).toBe(
      "2025년 12월 31일 14:05",
    );
  });

  it("읽을 수 없는 시각은 빈 글이다", () => {
    expect(formatMessageTime("어제", "ko", NOW, SEOUL)).toBe("");
  });
});

describe("isNearBottom", () => {
  it("맨 아래와 그 가까이는 맨 아래로 친다", () => {
    expect(isNearBottom({ scrollTop: 640, clientHeight: 360, scrollHeight: 1000 })).toBe(true);
    expect(isNearBottom({ scrollTop: 600, clientHeight: 360, scrollHeight: 1000 })).toBe(true);
  });

  it("위로 올려 두면 맨 아래가 아니다", () => {
    expect(isNearBottom({ scrollTop: 200, clientHeight: 360, scrollHeight: 1000 })).toBe(false);
  });

  it("굴릴 것이 없는 짧은 목록은 맨 아래다", () => {
    expect(isNearBottom({ scrollTop: 0, clientHeight: 360, scrollHeight: 120 })).toBe(true);
  });
});
