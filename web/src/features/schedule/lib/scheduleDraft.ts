/**
 * @file scheduleDraft.ts
 * @description 예약 창의 양식 값 — 새 예약의 처음 값, 예약에서 양식으로, 양식에서 API의 요청으로 바꾸고 빠진 것을 찾습니다.
 * @module features/schedule/lib/scheduleDraft
 */

import type {
  CreatableKind,
  DraftProblem,
  Schedule,
  ScheduleDraft,
} from "@/features/schedule/types/schedule";

const DEFAULT_AT = "07:00";

/**
 * 날짜를 이 화면의 시간대로 "2026-12-03" 꼴로 적습니다.
 * @param {Date} date - 날짜
 * @returns {string} 연-월-일
 */
export function toDateText(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/**
 * 새 예약의 처음 값을 만듭니다. 알람은 PC를 깨우고, 그 밖은 깨우지 않습니다.
 * @param {CreatableKind} kind - 만들 종류
 * @param {Date} now - 지금 시각. 한 번만 하는 예약의 날짜를 오늘로 채웁니다.
 * @returns {ScheduleDraft} 양식의 처음 값
 */
export function newDraft(kind: CreatableKind, now: Date): ScheduleDraft {
  return {
    kind,
    title: "",
    command: "",
    repeat: "daily",
    at: DEFAULT_AT,
    on: toDateText(now),
    weekdays: [],
    isEnabled: true,
    wakesPc: kind === "alarm",
    shutsDownAfter: false,
    missedPolicy: "skip",
    unattendedGrade: 0,
  };
}

/**
 * 종류를 바꾼 양식 값을 만듭니다. 그 종류에 없는 값은 처음 값으로 되돌립니다.
 * @param {ScheduleDraft} draft - 지금 값
 * @param {CreatableKind} kind - 새 종류
 * @returns {ScheduleDraft} 바뀐 값
 */
export function withKind(draft: ScheduleDraft, kind: CreatableKind): ScheduleDraft {
  const isCommand = kind === "command";
  return {
    ...draft,
    kind,
    wakesPc: kind === "alarm",
    command: isCommand ? draft.command : "",
    shutsDownAfter: isCommand ? draft.shutsDownAfter : false,
    unattendedGrade: isCommand ? draft.unattendedGrade : 0,
  };
}

/**
 * 있는 예약을 양식 값으로 바꿉니다.
 * @param {Schedule} schedule - 고칠 예약
 * @param {Date} now - 지금 시각. 되풀이되는 예약을 한 번으로 바꿀 때의 날짜를 오늘로 채웁니다.
 * @returns {ScheduleDraft} 양식 값
 */
export function toDraft(schedule: Schedule, now: Date): ScheduleDraft {
  return {
    kind: schedule.kind,
    title: schedule.title,
    command: schedule.command ?? "",
    repeat: schedule.when.repeat,
    at: schedule.when.at,
    on: schedule.when.on ?? toDateText(now),
    weekdays: schedule.when.weekdays,
    isEnabled: schedule.isEnabled,
    wakesPc: schedule.wakesPc,
    shutsDownAfter: schedule.shutsDownAfter,
    missedPolicy: schedule.missedPolicy,
    unattendedGrade: schedule.unattendedGrade,
  };
}

/**
 * 양식에서 빠졌거나 틀린 것을 찾습니다.
 * @param {ScheduleDraft} draft - 양식 값
 * @returns {DraftProblem | null} 처음 찾은 문제. 없으면 null
 */
export function findProblem(draft: ScheduleDraft): DraftProblem | null {
  if (draft.title.trim() === "") {
    return "titleMissing";
  }
  if (draft.kind === "command" && draft.command.trim() === "") {
    return "commandMissing";
  }
  if (draft.repeat === "once" && draft.on === "") {
    return "dateMissing";
  }
  if (draft.repeat === "weekly" && draft.weekdays.length === 0) {
    return "weekdaysMissing";
  }
  return null;
}

/**
 * 양식의 때를 API의 모양으로 바꿉니다. 반복 방식에 맞지 않는 날짜와 요일은 뺍니다.
 * @param {ScheduleDraft} draft - 양식 값
 * @returns {Record<string, unknown>} when의 JSON
 */
function whenBody(draft: ScheduleDraft): Record<string, unknown> {
  const weekdays = draft.repeat === "weekly" ? [...draft.weekdays].sort((a, b) => a - b) : [];
  return {
    repeat: draft.repeat,
    at: draft.at,
    on: draft.repeat === "once" ? draft.on : null,
    weekdays,
  };
}

/**
 * 양식 값을 예약을 고치는 요청으로 바꿉니다. 종류에 없는 항목은 보내지 않습니다.
 * @param {ScheduleDraft} draft - 양식 값
 * @returns {Record<string, unknown>} PATCH 요청의 내용
 */
export function toUpdateBody(draft: ScheduleDraft): Record<string, unknown> {
  const body: Record<string, unknown> = {
    title: draft.title.trim(),
    when: whenBody(draft),
    is_enabled: draft.isEnabled,
  };
  // 전원 예약은 때와 이름, 켜짐만 고칩니다.
  if (draft.kind === "power") {
    return body;
  }
  body.wakes_pc = draft.wakesPc;
  body.missed_policy = draft.missedPolicy;
  if (draft.kind === "command") {
    body.command = draft.command.trim();
    body.shuts_down_after = draft.shutsDownAfter;
    body.unattended_grade = draft.unattendedGrade;
  }
  return body;
}

/**
 * 양식 값을 예약을 만드는 요청으로 바꿉니다.
 * @param {ScheduleDraft} draft - 양식 값
 * @returns {Record<string, unknown>} POST 요청의 내용
 */
export function toCreateBody(draft: ScheduleDraft): Record<string, unknown> {
  return { kind: draft.kind, ...toUpdateBody(draft) };
}
