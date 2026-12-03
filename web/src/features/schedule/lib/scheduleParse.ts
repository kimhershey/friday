/**
 * @file scheduleParse.ts
 * @description 웹 서버가 준 예약 목록의 모양을 확인해 읽습니다.
 * @module features/schedule/lib/scheduleParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MISSED_POLICIES,
  REPEATS,
  RUN_STATUSES,
  SCHEDULE_KINDS,
  UNATTENDED_GRADES,
  WAKE_TIMER_STATES,
  type LastRun,
  type Schedule,
  type ScheduleBoard,
  type ScheduleWhen,
  type WakeTimerState,
} from "@/features/schedule/types/schedule";

const CLOCK_LENGTH = "07:00".length;

/**
 * 값이 글이면 그대로, 아니면 null로 읽습니다.
 * @param {unknown} value - 확인할 값
 * @returns {string | null} 글 또는 null
 */
function optionalText(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/**
 * 예약이 돌아오는 때를 읽습니다. 시각은 초를 떼고 "07:00" 꼴로 둡니다.
 * @param {unknown} data - when의 JSON
 * @returns {ScheduleWhen | null} 읽은 값. 모양이 다르면 null
 */
function parseWhen(data: unknown): ScheduleWhen | null {
  if (!isRecord(data)) {
    return null;
  }
  const repeat = REPEATS.find((item) => item === data.repeat);
  const { at, weekdays } = data;
  if (repeat === undefined || typeof at !== "string" || !Array.isArray(weekdays)) {
    return null;
  }
  if (!weekdays.every((day) => typeof day === "number")) {
    return null;
  }
  return { repeat, at: at.slice(0, CLOCK_LENGTH), on: optionalText(data.on), weekdays };
}

/**
 * 마지막으로 돌아온 것의 요약을 읽습니다.
 * @param {unknown} data - last_run의 JSON
 * @returns {LastRun | null} 읽은 값. 없거나 모양이 다르면 null
 */
function parseLastRun(data: unknown): LastRun | null {
  if (!isRecord(data)) {
    return null;
  }
  const status = RUN_STATUSES.find((item) => item === data.status);
  const expectedAt: unknown = data.expected_at;
  if (status === undefined || typeof expectedAt !== "string") {
    return null;
  }
  return { status, expectedAt, resultSummary: optionalText(data.result_summary) };
}

/**
 * 예약 하나를 읽습니다.
 * @param {unknown} data - 예약의 JSON
 * @returns {Schedule | null} 읽은 예약. 모양이 다르면 null
 */
export function parseSchedule(data: unknown): Schedule | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, title } = data;
  const kind = SCHEDULE_KINDS.find((item) => item === data.kind);
  const missedPolicy = MISSED_POLICIES.find((item) => item === data.missed_policy);
  const unattendedGrade = UNATTENDED_GRADES.find((item) => item === data.unattended_grade);
  const when = parseWhen(data.when);
  if (typeof id !== "string" || typeof title !== "string" || when === null) {
    return null;
  }
  if (kind === undefined || missedPolicy === undefined || unattendedGrade === undefined) {
    return null;
  }
  const flags = [data.is_enabled, data.wakes_pc, data.shuts_down_after];
  if (!flags.every((flag) => typeof flag === "boolean")) {
    return null;
  }
  return {
    id,
    kind,
    title,
    command: optionalText(data.command),
    when,
    isEnabled: data.is_enabled === true,
    wakesPc: data.wakes_pc === true,
    shutsDownAfter: data.shuts_down_after === true,
    missedPolicy,
    unattendedGrade,
    nextRunAt: optionalText(data.next_run_at),
    lastRun: parseLastRun(data.last_run),
  };
}

/**
 * 깨우기 타이머의 상태를 읽습니다.
 * @param {unknown} value - 상태의 이름
 * @returns {WakeTimerState | null} 아는 상태. 없거나 모르는 값이면 null
 */
function parseWakeTimer(value: unknown): WakeTimerState | null {
  const found = WAKE_TIMER_STATES.find((state) => state === value);
  return found ?? null;
}

/**
 * 예약 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {ScheduleBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseScheduleBoard(data: unknown): ScheduleBoard | null {
  if (!isRecord(data) || !Array.isArray(data.items) || typeof data.max_count !== "number") {
    return null;
  }
  const items: Schedule[] = [];
  for (const entry of data.items) {
    const schedule = parseSchedule(entry);
    if (schedule === null) {
      return null;
    }
    items.push(schedule);
  }
  return {
    items,
    nextWakeAt: optionalText(data.next_wake_at),
    wakeTimer: parseWakeTimer(data.wake_timer),
    maxCount: data.max_count,
  };
}
