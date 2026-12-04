/**
 * @file backup.test.ts
 * @description 백업의 상태 읽기, 주기 요청 거르기, 시각과 크기 적기를 확인합니다.
 * @module features/settings/lib/backup.test
 */

import { describe, expect, it } from "vitest";

import {
  formatBackupHour,
  formatBackupSize,
  formatBackupTime,
  isBackupSchedule,
  parseBackupOverview,
  sanitizeBackupSettings,
} from "@/features/settings/lib/backup";

const OVERVIEW = {
  schedule: "daily",
  hour: 3,
  keep: 7,
  last_backup_at: "2026-12-03T18:00:00Z",
  is_running: false,
  last_error: null,
  folder: "D:\\friday\\storage\\backups",
  files: [
    {
      name: "friday-backup-20261203-180000.zip",
      created_at: "2026-12-03T18:00:00Z",
      size_bytes: 2048,
    },
  ],
};

describe("parseBackupOverview", () => {
  it("백엔드가 준 상태를 화면의 이름으로 읽는다", () => {
    expect(parseBackupOverview(OVERVIEW)).toEqual({
      schedule: "daily",
      hour: 3,
      keep: 7,
      lastBackupAt: "2026-12-03T18:00:00Z",
      isRunning: false,
      lastError: null,
      folder: "D:\\friday\\storage\\backups",
      files: [
        {
          name: "friday-backup-20261203-180000.zip",
          createdAt: "2026-12-03T18:00:00Z",
          sizeBytes: 2048,
        },
      ],
    });
  });

  it("백업이 아직 없고 폴더를 모르는 상태도 읽는다", () => {
    const parsed = parseBackupOverview({
      ...OVERVIEW,
      last_backup_at: null,
      folder: null,
      files: [],
    });

    expect(parsed?.lastBackupAt).toBeNull();
    expect(parsed?.folder).toBeNull();
    expect(parsed?.files).toEqual([]);
  });

  it("모르는 주기나 모양이 다른 값은 받지 않는다", () => {
    expect(parseBackupOverview({ ...OVERVIEW, schedule: "hourly" })).toBeNull();
    expect(parseBackupOverview({ ...OVERVIEW, is_running: "no" })).toBeNull();
    expect(parseBackupOverview({ ...OVERVIEW, files: [{ name: "a.zip" }] })).toBeNull();
    expect(parseBackupOverview(null)).toBeNull();
  });
});

describe("sanitizeBackupSettings", () => {
  it("아는 주기만 넘긴다", () => {
    expect(sanitizeBackupSettings({ schedule: "weekly" })).toEqual({ schedule: "weekly" });
    expect(sanitizeBackupSettings({ schedule: "off" })).toEqual({ schedule: "off" });
  });

  it("모르는 주기, 모르는 항목, 빈 요청은 받지 않는다", () => {
    expect(sanitizeBackupSettings({ schedule: "hourly" })).toBeNull();
    expect(sanitizeBackupSettings({ schedule: "daily", keep: 100 })).toBeNull();
    expect(sanitizeBackupSettings({})).toBeNull();
  });
});

describe("isBackupSchedule", () => {
  it("주기의 이름만 참으로 본다", () => {
    expect(isBackupSchedule("daily")).toBe(true);
    expect(isBackupSchedule("monthly")).toBe(false);
    expect(isBackupSchedule(3)).toBe(false);
  });
});

describe("백업의 시각과 크기 적기", () => {
  it("시를 두 자리로 적는다", () => {
    expect(formatBackupHour(3)).toBe("03:00");
    expect(formatBackupHour(23)).toBe("23:00");
    expect(formatBackupHour(99)).toBe("23:00");
  });

  it("시각을 달, 날, 시, 분으로 적는다", () => {
    const local = new Date(2026, 10, 29, 3, 0).toISOString();

    expect(formatBackupTime(local)).toBe("11-29 03:00");
    expect(formatBackupTime("시각이 아님")).toBe("");
  });

  it("크기를 읽기 쉬운 단위로 적는다", () => {
    expect(formatBackupSize(512)).toBe("512B");
    expect(formatBackupSize(1536)).toBe("1.5KB");
    expect(formatBackupSize(5 * 1024 * 1024)).toBe("5.0MB");
  });
});
