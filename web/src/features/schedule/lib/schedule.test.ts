/**
 * @file schedule.test.ts
 * @description 예약 창이 목록을 읽고, 날과 시각을 가리고, 양식 값을 요청으로 바꾸는 계산을 확인합니다.
 * @module features/schedule/lib/schedule.test
 */

import { describe, expect, it } from "vitest";

import {
  findProblem,
  newDraft,
  toCreateBody,
  toDateText,
  toDraft,
  toUpdateBody,
  withKind,
} from "@/features/schedule/lib/scheduleDraft";
import { parseScheduleBoard } from "@/features/schedule/lib/scheduleParse";
import {
  clockText,
  countByFilter,
  dayMark,
  filterSchedules,
  lastRunNote,
  wakeProblem,
  wakingSchedule,
} from "@/features/schedule/lib/scheduleView";
import type { Schedule, ScheduleBoard } from "@/features/schedule/types/schedule";

const NEWS = {
  id: "7f0c9f0e-5a3e-4c58-9a8c-0e6d6a1f2b11",
  kind: "command",
  title: "아침 뉴스 요약",
  command: "오늘 아침 주요 뉴스를 찾아 요약해서 읽어 줘",
  when: { repeat: "daily", at: "07:00:00", on: null, weekdays: [] },
  is_enabled: true,
  wakes_pc: true,
  shuts_down_after: false,
  missed_policy: "skip",
  unattended_grade: 1,
  next_run_at: "2026-12-03T22:00:00Z",
  last_run_at: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  last_run: {
    status: "missed",
    was_missed: true,
    expected_at: "2026-12-02T22:00:00Z",
    finished_at: "2026-12-03T01:00:00Z",
    result_summary: null,
  },
};

const ALARM = {
  ...NEWS,
  id: "0b0f6f51-2f1f-4f0e-8a56-0d6b8a2f9c22",
  kind: "alarm",
  title: "기상",
  command: null,
  unattended_grade: 0,
  last_run: null,
};

/** 테스트에 쓸 예약 목록을 읽습니다. */
function board(
  items: unknown[],
  nextWakeAt: string | null = null,
  wakeTimer: unknown = null,
): ScheduleBoard {
  const parsed = parseScheduleBoard({
    items,
    next_wake_at: nextWakeAt,
    wake_timer: wakeTimer,
    max_count: 200,
  });
  if (parsed === null) {
    throw new Error("읽을 수 없는 목록");
  }
  return parsed;
}

/** 테스트에 쓸 예약 하나를 읽습니다. */
function schedule(data: unknown): Schedule {
  return board([data]).items[0];
}

describe("parseScheduleBoard", () => {
  it("예약을 읽고 시각의 초를 뗀다", () => {
    const parsed = board([NEWS, ALARM], "2026-12-03T22:00:00Z");

    expect(parsed.maxCount).toBe(200);
    expect(parsed.nextWakeAt).toBe("2026-12-03T22:00:00Z");
    expect(parsed.items[0]).toEqual({
      id: NEWS.id,
      kind: "command",
      title: "아침 뉴스 요약",
      command: NEWS.command,
      when: { repeat: "daily", at: "07:00", on: null, weekdays: [] },
      isEnabled: true,
      wakesPc: true,
      shutsDownAfter: false,
      missedPolicy: "skip",
      unattendedGrade: 1,
      nextRunAt: "2026-12-03T22:00:00Z",
      lastRun: { status: "missed", expectedAt: "2026-12-02T22:00:00Z", resultSummary: null },
    });
    expect(parsed.items[1].lastRun).toBeNull();
  });

  it("모양이 다른 예약이 하나라도 있으면 전체를 받지 않는다", () => {
    const wrong = [
      { ...NEWS, kind: "timer" },
      { ...NEWS, unattended_grade: 3 },
      { ...NEWS, when: { ...NEWS.when, repeat: "hourly" } },
      { ...NEWS, is_enabled: "yes" },
    ];

    for (const item of wrong) {
      expect(parseScheduleBoard({ items: [ALARM, item], max_count: 200 })).toBeNull();
    }
    expect(parseScheduleBoard({ items: [] })).toBeNull();
  });
});

describe("목록에 보일 값", () => {
  it("종류의 묶음으로 거르고 건수를 센다", () => {
    const power = { ...ALARM, id: "p", kind: "power", title: "PC 종료", command: "shutdown" };
    const reminder = { ...ALARM, id: "r", kind: "reminder", title: "회의" };
    const { items } = board([NEWS, ALARM, power, reminder]);

    expect(countByFilter(items)).toEqual({ all: 4, alerts: 2, commands: 1 });
    expect(filterSchedules(items, "alerts").map((item) => item.title)).toEqual(["기상", "회의"]);
    expect(filterSchedules(items, "commands").map((item) => item.title)).toEqual([
      "아침 뉴스 요약",
    ]);
  });

  it("오늘, 내일, 이번 주의 요일, 더 먼 날짜를 가린다", () => {
    // 2026년 12월 3일은 목요일입니다.
    const now = new Date(2026, 11, 3, 14, 30);

    expect(dayMark(new Date(2026, 11, 3, 23, 59), now)).toEqual({ type: "today" });
    expect(dayMark(new Date(2026, 11, 4, 0, 0), now)).toEqual({ type: "tomorrow" });
    expect(dayMark(new Date(2026, 11, 5, 2, 0), now)).toEqual({ type: "weekday", weekday: 5 });
    expect(dayMark(new Date(2026, 11, 9, 7, 0), now)).toEqual({ type: "weekday", weekday: 2 });
    expect(dayMark(new Date(2026, 11, 10, 7, 0), now)).toEqual({ type: "date", month: 12, day: 10 });
    expect(dayMark(new Date(2026, 11, 2, 7, 0), now)).toEqual({ type: "date", month: 12, day: 2 });
    expect(clockText(new Date(2026, 11, 3, 7, 5))).toBe("07:05");
  });

  it("마지막 수행이 놓쳤거나 실패했을 때만 덧붙인다", () => {
    const now = new Date(2026, 11, 3, 14, 30);
    const today = new Date(2026, 11, 3, 7, 0).toISOString();
    const yesterday = new Date(2026, 11, 2, 7, 0).toISOString();
    const run = { status: "missed", expectedAt: today, resultSummary: null } as const;

    expect(lastRunNote(run, now)).toBe("missedToday");
    expect(lastRunNote({ ...run, expectedAt: yesterday }, now)).toBe("missed");
    expect(lastRunNote({ ...run, status: "failed" }, now)).toBe("failed");
    expect(lastRunNote({ ...run, status: "succeeded" }, now)).toBeNull();
    expect(lastRunNote(null, now)).toBeNull();
  });

  it("다음에 PC를 깨우는 예약을 찾는다", () => {
    const later = { ...ALARM, next_run_at: "2026-12-04T22:00:00Z" };
    const off = { ...NEWS, id: "off", wakes_pc: false };

    expect(wakingSchedule(board([off, later, NEWS], NEWS.next_run_at))?.title).toBe(
      "아침 뉴스 요약",
    );
    expect(wakingSchedule(board([off], NEWS.next_run_at))).toBeNull();
    expect(wakingSchedule(board([NEWS]))).toBeNull();
  });
});

describe("양식 값", () => {
  const now = new Date(2026, 11, 3, 14, 30);

  it("새 예약은 오늘 날짜와 종류에 맞는 처음 값으로 연다", () => {
    const alarm = newDraft("alarm", now);
    const command = withKind({ ...alarm, title: "뉴스" }, "command");

    expect(toDateText(now)).toBe("2026-12-03");
    expect([alarm.repeat, alarm.at, alarm.on, alarm.wakesPc]).toEqual([
      "daily",
      "07:00",
      "2026-12-03",
      true,
    ]);
    // 종류를 바꾸면 PC를 깨울지는 그 종류의 처음 값으로 돌아가고, 적은 이름은 남습니다.
    expect([command.kind, command.title, command.wakesPc]).toEqual(["command", "뉴스", false]);
    const back = withKind({ ...command, command: "요약해 줘", unattendedGrade: 2 }, "reminder");
    expect([back.command, back.unattendedGrade, back.shutsDownAfter]).toEqual(["", 0, false]);
  });

  it("빠진 것을 차례로 찾는다", () => {
    const draft = { ...newDraft("command", now), title: "뉴스", command: "요약해 줘" };

    expect(findProblem(draft)).toBeNull();
    expect(findProblem({ ...draft, title: "  " })).toBe("titleMissing");
    expect(findProblem({ ...draft, command: "" })).toBe("commandMissing");
    expect(findProblem({ ...draft, repeat: "once", on: "" })).toBe("dateMissing");
    expect(findProblem({ ...draft, repeat: "weekly" })).toBe("weekdaysMissing");
    expect(findProblem({ ...draft, kind: "alarm", command: "" })).toBeNull();
  });

  it("명령 예약을 만드는 요청에는 명령 예약의 값이 모두 든다", () => {
    const draft = {
      ...newDraft("command", now),
      title: " 사진 백업 ",
      command: " 사진을 백업해 줘 ",
      repeat: "weekly" as const,
      weekdays: [5, 0],
      at: "02:00",
      unattendedGrade: 1 as const,
    };

    expect(toCreateBody(draft)).toEqual({
      kind: "command",
      title: "사진 백업",
      command: "사진을 백업해 줘",
      when: { repeat: "weekly", at: "02:00", on: null, weekdays: [0, 5] },
      is_enabled: true,
      wakes_pc: false,
      shuts_down_after: false,
      missed_policy: "skip",
      unattended_grade: 1,
    });
  });

  it("종류에 없는 항목은 보내지 않는다", () => {
    const alarm = { ...toDraft(schedule(ALARM), now), repeat: "once" as const, on: "2026-12-24" };
    const power = toDraft(
      schedule({ ...ALARM, kind: "power", title: "PC 종료", command: "shutdown" }),
      now,
    );

    expect(toUpdateBody(alarm)).toEqual({
      title: "기상",
      when: { repeat: "once", at: "07:00", on: "2026-12-24", weekdays: [] },
      is_enabled: true,
      wakes_pc: true,
      missed_policy: "skip",
    });
    // 전원 예약은 이름과 때, 켜짐만 고칩니다. 동작의 부호는 보내지 않습니다.
    expect(Object.keys(toUpdateBody(power))).toEqual(["title", "when", "is_enabled"]);
  });
});

describe("wakeProblem", () => {
  const wakeAt = "2026-12-03T22:00:00Z";

  it("깨울 예약이 있는데 타이머를 걸지 못했으면 까닭을 알린다", () => {
    expect(wakeProblem(board([ALARM], wakeAt, "unsupported"))).toBe("unsupported");
    expect(wakeProblem(board([ALARM], wakeAt, "failed"))).toBe("failed");
  });

  it("걸었거나, 아직 모르거나, 깨울 예약이 없으면 알리지 않는다", () => {
    expect(wakeProblem(board([ALARM], wakeAt, "armed"))).toBeNull();
    expect(wakeProblem(board([ALARM], wakeAt, null))).toBeNull();
    expect(wakeProblem(board([ALARM], wakeAt, "dreaming"))).toBeNull();
    expect(wakeProblem(board([], null, "unsupported"))).toBeNull();
  });
});
