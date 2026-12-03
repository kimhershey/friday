/**
 * @file scheduleView.ts
 * @description 예약 창에 보일 값의 계산 — 종류로 거르기, 다음 시각의 날과 시각, 마지막 수행의 덧붙임입니다.
 * @module features/schedule/lib/scheduleView
 */

import type {
  KindFilter,
  LastRun,
  Schedule,
  ScheduleBoard,
  ScheduleKind,
} from "@/features/schedule/types/schedule";

const MS_PER_DAY = 24 * 60 * 60 * 1000;
const DAYS_IN_WEEK = 7;

/** 거르는 묶음마다 들어가는 종류. 전원 예약은 전체에서만 보입니다. */
const FILTER_KINDS: Readonly<Record<KindFilter, readonly ScheduleKind[]>> = {
  all: ["alarm", "reminder", "command", "power"],
  alerts: ["alarm", "reminder"],
  commands: ["command"],
};

/**
 * 고른 묶음에 드는 예약만 남깁니다.
 * @param {readonly Schedule[]} items - 예약
 * @param {KindFilter} filter - 고른 묶음
 * @returns {Schedule[]} 남은 예약(받은 순서 그대로)
 */
export function filterSchedules(items: readonly Schedule[], filter: KindFilter): Schedule[] {
  const kinds = FILTER_KINDS[filter];
  return items.filter((item) => kinds.includes(item.kind));
}

/**
 * 묶음마다 예약이 몇 건인지 셉니다.
 * @param {readonly Schedule[]} items - 예약
 * @returns {Record<KindFilter, number>} 묶음의 건수
 */
export function countByFilter(items: readonly Schedule[]): Record<KindFilter, number> {
  return {
    all: items.length,
    alerts: filterSchedules(items, "alerts").length,
    commands: filterSchedules(items, "commands").length,
  };
}

/** 어느 날인지. 문구를 고를 때 씁니다. 요일은 월요일이 0입니다. */
export type DayMark =
  | { type: "today" }
  | { type: "tomorrow" }
  | { type: "weekday"; weekday: number }
  | { type: "date"; month: number; day: number };

/**
 * 그 날의 0시를 이 화면의 시간대로 셉니다.
 * @param {Date} date - 날짜
 * @returns {number} 0시의 시각(ms)
 */
function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/**
 * 시각이 오늘인지, 내일인지, 이번 주의 어느 요일인지, 더 먼 날짜인지 정합니다.
 * @param {Date} moment - 볼 시각
 * @param {Date} now - 지금 시각
 * @returns {DayMark} 날의 구분
 */
export function dayMark(moment: Date, now: Date): DayMark {
  const days = Math.round((startOfDay(moment) - startOfDay(now)) / MS_PER_DAY);
  if (days === 0) {
    return { type: "today" };
  }
  if (days === 1) {
    return { type: "tomorrow" };
  }
  if (days > 1 && days < DAYS_IN_WEEK) {
    // Date의 요일은 일요일이 0입니다. 월요일이 0이 되게 돌립니다.
    return { type: "weekday", weekday: (moment.getDay() + DAYS_IN_WEEK - 1) % DAYS_IN_WEEK };
  }
  return { type: "date", month: moment.getMonth() + 1, day: moment.getDate() };
}

/**
 * 시각을 이 화면의 시간대로 "07:00" 꼴로 적습니다.
 * @param {Date} moment - 시각
 * @returns {string} 시와 분
 */
export function clockText(moment: Date): string {
  const hours = String(moment.getHours()).padStart(2, "0");
  const minutes = String(moment.getMinutes()).padStart(2, "0");
  return `${hours}:${minutes}`;
}

/**
 * ISO 8601 글을 시각으로 읽습니다.
 * @param {string | null} isoTime - 시각의 글
 * @returns {Date | null} 읽은 시각. 없거나 읽을 수 없으면 null
 */
export function readMoment(isoTime: string | null): Date | null {
  if (isoTime === null) {
    return null;
  }
  const moment = new Date(isoTime);
  return Number.isNaN(moment.getTime()) ? null : moment;
}

/** 마지막 수행에서 목록에 덧붙일 것. 문구를 고를 때 씁니다. */
export type LastRunNote = "missedToday" | "missed" | "failed";

/**
 * 마지막으로 돌아온 것이 놓쳤거나 실패했으면 덧붙일 말을 고릅니다.
 * @param {LastRun | null} lastRun - 마지막 수행
 * @param {Date} now - 지금 시각
 * @returns {LastRunNote | null} 덧붙일 말. 잘 끝났거나 돌아온 적이 없으면 null
 */
export function lastRunNote(lastRun: LastRun | null, now: Date): LastRunNote | null {
  if (lastRun === null) {
    return null;
  }
  if (lastRun.status === "failed") {
    return "failed";
  }
  if (lastRun.status !== "missed") {
    return null;
  }
  const expected = readMoment(lastRun.expectedAt);
  const isToday = expected !== null && dayMark(expected, now).type === "today";
  return isToday ? "missedToday" : "missed";
}

/**
 * 다음에 PC를 깨우는 예약을 찾습니다.
 * @param {ScheduleBoard} board - 예약 목록
 * @returns {Schedule | null} 깨우는 예약. 없으면 null
 */
export function wakingSchedule(board: ScheduleBoard): Schedule | null {
  if (board.nextWakeAt === null) {
    return null;
  }
  const wakeMs = Date.parse(board.nextWakeAt);
  const found = board.items.find((item) => {
    const isWaking = item.isEnabled && item.wakesPc && item.nextRunAt !== null;
    return isWaking && Date.parse(item.nextRunAt ?? "") === wakeMs;
  });
  return found ?? null;
}

/** 잠든 PC를 예약이 깨우지 못할 때의 까닭. */
export type WakeProblem = "unsupported" | "failed";

/**
 * 깨워야 하는 예약이 있는데 깨우기 타이머를 걸지 못했는지 봅니다.
 * @param {ScheduleBoard} board - 예약 목록
 * @returns {WakeProblem | null} 걸지 못한 까닭. 깨울 예약이 없거나 걸었으면 null
 */
export function wakeProblem(board: ScheduleBoard): WakeProblem | null {
  if (board.nextWakeAt === null) {
    return null;
  }
  if (board.wakeTimer === "unsupported" || board.wakeTimer === "failed") {
    return board.wakeTimer;
  }
  return null;
}
