/**
 * @file quietHours.test.ts
 * @description 조용한 시간 설정을 읽고, 바꾸는 요청의 내용을 만들고 거르는 것을 확인합니다.
 * @module features/settings/lib/quietHours.test
 */

import { describe, expect, it } from "vitest";

import {
  isClockText,
  parseQuietHours,
  sanitizeQuietHoursPatch,
  toQuietHoursBody,
} from "@/features/settings/lib/quietHours";

const JSON_SETTINGS = {
  is_enabled: true,
  start: "23:00:00",
  end: "07:30:00",
  rings: "alarms",
  is_quiet_now: false,
};

describe("parseQuietHours", () => {
  it("시각은 시와 분만 읽는다", () => {
    expect(parseQuietHours(JSON_SETTINGS)).toEqual({
      isEnabled: true,
      start: "23:00",
      end: "07:30",
      rings: "alarms",
      isQuietNow: false,
    });
    expect(parseQuietHours({ ...JSON_SETTINGS, end: "06:15" })?.end).toBe("06:15");
  });

  it("모양이 다르면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      "23:00",
      { ...JSON_SETTINGS, is_enabled: "yes" },
      { ...JSON_SETTINGS, start: "25:00:00" },
      { ...JSON_SETTINGS, end: 7 },
      { ...JSON_SETTINGS, rings: "everything" },
      { ...JSON_SETTINGS, is_quiet_now: undefined },
    ];

    for (const data of cases) {
      expect(parseQuietHours(data)).toBeNull();
    }
  });
});

describe("isClockText", () => {
  it("00:00부터 23:59까지만 시각으로 본다", () => {
    expect(["00:00", "07:05", "23:59"].every(isClockText)).toBe(true);
    expect(["24:00", "7:05", "12:60", "", "12:00:00", 700].some(isClockText)).toBe(false);
  });
});

describe("toQuietHoursBody", () => {
  it("적은 항목만 백엔드의 이름으로 옮긴다", () => {
    expect(toQuietHoursBody({ isEnabled: false })).toEqual({ is_enabled: false });
    expect(
      toQuietHoursBody({ start: "22:00", end: "06:00", rings: "alarms_and_reminders" }),
    ).toEqual({ start: "22:00", end: "06:00", rings: "alarms_and_reminders" });
  });
});

describe("sanitizeQuietHoursPatch", () => {
  it("아는 항목은 그대로 넘긴다", () => {
    const body = { is_enabled: true, start: "22:30", end: "06:00", rings: "alarms" };

    expect(sanitizeQuietHoursPatch(body)).toEqual(body);
  });

  it("비었거나, 모르는 항목이나 모양이 다른 값이 있으면 받지 않는다", () => {
    const cases: Record<string, unknown>[] = [
      {},
      { is_enabled: "true" },
      { start: "22:30:00" },
      { end: "오전 7시" },
      { rings: "none" },
      { is_enabled: true, is_quiet_now: true },
      { start: "22:30", volume: 3 },
    ];

    for (const body of cases) {
      expect(sanitizeQuietHoursPatch(body)).toBeNull();
    }
  });
});
