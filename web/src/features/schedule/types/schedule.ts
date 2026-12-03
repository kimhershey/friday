/**
 * @file schedule.ts
 * @description 예약(WEB-SCHD)의 타입 — 알람, 알림, 명령 예약, 전원 예약과 예약 창의 양식 값입니다.
 * @module features/schedule/types/schedule
 *
 * 낱말은 백엔드(shared/domain/schedules.py, backend/app/schemas/schedules.py)와 같습니다.
 */

/** 예약의 종류. 전원 예약("30분 뒤에 꺼 줘")은 음성으로만 만들고, 화면에서는 때를 고치거나 지웁니다. */
export const SCHEDULE_KINDS = ["alarm", "reminder", "command", "power"] as const;

export type ScheduleKind = (typeof SCHEDULE_KINDS)[number];

/** 화면에서 새로 만들 수 있는 종류. */
export const CREATABLE_KINDS = ["alarm", "reminder", "command"] as const;

export type CreatableKind = (typeof CREATABLE_KINDS)[number];

/** 되풀이되는 방식. 놓인 순서가 고르는 칸의 순서입니다(시안 WSched). */
export const REPEATS = ["daily", "weekdays", "weekly", "once"] as const;

export type Repeat = (typeof REPEATS)[number];

/** PC가 꺼져 있어 놓쳤을 때의 처리. */
export const MISSED_POLICIES = ["skip", "run"] as const;

export type MissedPolicy = (typeof MISSED_POLICIES)[number];

/** 사람이 없을 때 써도 되는 도구의 가장 높은 등급. 놓인 순서가 고르는 칸의 순서입니다. */
export const UNATTENDED_GRADES = [1, 2, 0] as const;

export type UnattendedGrade = (typeof UNATTENDED_GRADES)[number];

/** 수행 기록의 상태. */
export const RUN_STATUSES = [
  "pending",
  "ringing",
  "snoozed",
  "dismissed",
  "unanswered",
  "notified",
  "running",
  "succeeded",
  "failed",
  "missed",
  "cancelled",
] as const;

export type RunStatus = (typeof RUN_STATUSES)[number];

/** 요일의 번호. 월요일이 0입니다. */
export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;

export type ScheduleWhen = {
  repeat: Repeat;
  /** 사용자가 있는 곳의 시각("07:00") */
  at: string;
  /** 한 번만 하는 예약의 날짜("2026-12-03"). 되풀이되는 예약에는 없습니다. */
  on: string | null;
  /** 매주 하는 예약의 요일(월요일이 0) */
  weekdays: readonly number[];
};

export type LastRun = {
  status: RunStatus;
  /** 돌아올 예정이던 때(ISO 8601) */
  expectedAt: string;
  /** 수행한 결과의 글(명령 예약) */
  resultSummary: string | null;
};

export type Schedule = {
  id: string;
  kind: ScheduleKind;
  title: string;
  /** 명령 예약이 시킬 일. 전원 예약이면 전원 동작의 부호 */
  command: string | null;
  when: ScheduleWhen;
  isEnabled: boolean;
  wakesPc: boolean;
  shutsDownAfter: boolean;
  missedPolicy: MissedPolicy;
  unattendedGrade: UnattendedGrade;
  /** 다음에 돌아오는 때(ISO 8601). 꺼져 있으면 null */
  nextRunAt: string | null;
  /** 마지막으로 돌아온 것. 돌아온 적이 없으면 null */
  lastRun: LastRun | null;
};

/** 작업 실행기가 건 깨우기 타이머의 상태. 백엔드(shared/domain/wake_status.py)와 같습니다. */
export const WAKE_TIMER_STATES = ["idle", "armed", "unsupported", "failed"] as const;

export type WakeTimerState = (typeof WAKE_TIMER_STATES)[number];

export type ScheduleBoard = {
  /** 예약(먼저 돌아오는 것부터) */
  items: readonly Schedule[];
  /** 다음에 PC를 깨우는 때(ISO 8601). 깨울 예약이 없으면 null */
  nextWakeAt: string | null;
  /** 깨우기 타이머의 상태. 아직 알려 온 적이 없으면 null */
  wakeTimer: WakeTimerState | null;
  /** 둘 수 있는 최대 건수 */
  maxCount: number;
};

/** 목록을 거르는 묶음(시안 WSched의 전체, 알람과 알림, 명령 예약). */
export const KIND_FILTERS = ["all", "alerts", "commands"] as const;

export type KindFilter = (typeof KIND_FILTERS)[number];

/** 예약 창의 양식에 적은 값. 새 예약과 고치기가 함께 씁니다. */
export type ScheduleDraft = {
  kind: ScheduleKind;
  title: string;
  command: string;
  repeat: Repeat;
  /** 시각("07:00") */
  at: string;
  /** 한 번만 하는 예약의 날짜("2026-12-03") */
  on: string;
  weekdays: readonly number[];
  isEnabled: boolean;
  wakesPc: boolean;
  shutsDownAfter: boolean;
  missedPolicy: MissedPolicy;
  unattendedGrade: UnattendedGrade;
};

/** 양식에서 빠졌거나 틀린 것. 문구를 고를 때 씁니다. */
export type DraftProblem = "titleMissing" | "commandMissing" | "dateMissing" | "weekdaysMissing";
