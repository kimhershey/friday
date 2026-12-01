/**
 * @file activityQuery.ts
 * @description 활동 기록을 거르는 조건을 API의 질의로 바꾸고, 받은 질의가 올바른지 확인합니다.
 * @module features/activity/lib/activityQuery
 *
 * 화면은 `buildActivityQuery`로 질의를 만들고, 웹 서버는 `sanitizeActivityQuery`로 아는 항목과
 * 올바른 값만 골라 백엔드로 넘깁니다.
 */

import {
  ACTIVITY_OUTCOMES,
  APPROVAL_STATUSES,
  MAX_GRADE,
  MIN_GRADE,
  type ActivityFilters,
  type ActivityOutcome,
  type ApprovalFilter,
  type ApprovalStatus,
  type GradeFilter,
  type ResultFilter,
} from "@/features/activity/types/activity";

/** 한 번에 가져오는 건수. */
export const ACTIVITY_PAGE_SIZE = 50;
/** 주 화면의 최근 수행 판에 보이는 건수(시안 Hud). */
export const RECENT_ACTIVITY_COUNT = 3;
/** 백엔드가 받는 한 번의 최대 건수와 찾는 말의 최대 길이. */
const MAX_LIMIT = 200;
export const MAX_SEARCH_CHARACTERS = 200;
const WEEK_DAYS = 7;
const DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

/** 결과를 거르는 선택과 백엔드의 결과 낱말. */
const OUTCOMES_BY_FILTER: Readonly<Record<ResultFilter, readonly ActivityOutcome[]>> = {
  all: [],
  succeeded: ["succeeded"],
  failed: ["failed", "timed_out", "invalid"],
  denied: ["denied", "refused"],
  cancelled: ["cancelled", "approval_timed_out"],
};

/** 승인을 거르는 선택과 백엔드의 승인 낱말. */
const APPROVALS_BY_FILTER: Readonly<Record<ApprovalFilter, readonly ApprovalStatus[]>> = {
  all: [],
  approved: ["approved"],
  denied: ["denied"],
  timed_out: ["timed_out"],
};

/** 등급을 거르는 선택과 등급. */
const GRADES_BY_FILTER: Readonly<Record<GradeFilter, readonly number[]>> = {
  all: [],
  direct: [0, 1],
  grade2: [2],
  grade3: [3],
  grade4: [4],
};

/**
 * "YYYY-MM-DD"를 이 PC 시간대의 그날 0시로 읽습니다.
 * @param {string} value - 날짜 글
 * @returns {Date | null} 그날 0시. 날짜가 아니면 null
 */
function parseLocalDate(value: string): Date | null {
  const match = DATE_PATTERN.exec(value);
  if (match === null) {
    return null;
  }
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * 날짜에 며칠을 더한 0시를 만듭니다.
 * @param {Date} date - 기준 날짜
 * @param {number} days - 더할 날 수(음수면 뺍니다)
 * @returns {Date} 더한 날의 0시
 */
function startOfDay(date: Date, days = 0): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

/**
 * 기간의 선택을 시작과 끝 시각으로 바꿉니다.
 * @param {ActivityFilters} filters - 거르는 조건
 * @param {Date} now - 지금 시각
 * @returns {{ since: Date | null; until: Date | null }} 시작(포함)과 끝(제외). 없으면 null
 */
function periodRange(
  filters: ActivityFilters,
  now: Date,
): { since: Date | null; until: Date | null } {
  if (filters.period === "today") {
    return { since: startOfDay(now), until: null };
  }
  if (filters.period === "week") {
    // 오늘을 넣어 7일입니다.
    return { since: startOfDay(now, 1 - WEEK_DAYS), until: null };
  }
  const from = parseLocalDate(filters.fromDate);
  const to = parseLocalDate(filters.toDate);
  return { since: from, until: to === null ? null : startOfDay(to, 1) };
}

/**
 * 거르는 조건을 활동 기록 API의 질의로 바꿉니다.
 * @param {ActivityFilters} filters - 거르는 조건
 * @param {number} offset - 건너뛸 건수
 * @param {Date} now - 지금 시각. 기간을 셀 때 씁니다.
 * @param {number} limit - 가져올 건수. 적지 않으면 한 쪽의 건수
 * @returns {URLSearchParams} API의 질의
 */
export function buildActivityQuery(
  filters: ActivityFilters,
  offset: number,
  now: Date,
  limit: number = ACTIVITY_PAGE_SIZE,
): URLSearchParams {
  const query = new URLSearchParams();

  // 찾는 말과 기간.
  const text = filters.text.trim().slice(0, MAX_SEARCH_CHARACTERS);
  if (text !== "") {
    query.set("q", text);
  }
  const { since, until } = periodRange(filters, now);
  if (since !== null) {
    query.set("since", since.toISOString());
  }
  if (until !== null) {
    query.set("until", until.toISOString());
  }

  // 결과, 승인, 등급.
  for (const outcome of OUTCOMES_BY_FILTER[filters.result]) {
    query.append("outcome", outcome);
  }
  for (const approval of APPROVALS_BY_FILTER[filters.approval]) {
    query.append("approval", approval);
  }
  for (const grade of GRADES_BY_FILTER[filters.grade]) {
    query.append("grade", String(grade));
  }

  query.set("limit", String(limit));
  query.set("offset", String(offset));
  return query;
}

/**
 * 글이 범위 안의 정수인지 확인합니다.
 * @param {string} value - 확인할 글
 * @param {number} min - 가장 작은 값
 * @param {number} max - 가장 큰 값
 * @returns {boolean} 범위 안의 정수면 true
 */
function isIntegerBetween(value: string, min: number, max: number): boolean {
  if (!/^\d{1,9}$/.test(value)) {
    return false;
  }
  const parsed = Number(value);
  return parsed >= min && parsed <= max;
}

/**
 * 받은 질의에서 아는 항목만 골라 다시 만듭니다. 값이 하나라도 올바르지 않으면 받지 않습니다.
 * @param {URLSearchParams} received - 브라우저가 보낸 질의
 * @returns {URLSearchParams | null} 백엔드로 넘길 질의. 올바르지 않으면 null
 */
export function sanitizeActivityQuery(received: URLSearchParams): URLSearchParams | null {
  const query = new URLSearchParams();

  // 여러 값을 받는 항목: 모든 값이 아는 낱말이어야 합니다.
  const outcomes = received.getAll("outcome");
  const approvals = received.getAll("approval");
  const grades = received.getAll("grade");
  const areWordsKnown =
    outcomes.every((value) => ACTIVITY_OUTCOMES.some((item) => item === value)) &&
    approvals.every((value) => APPROVAL_STATUSES.some((item) => item === value)) &&
    grades.every((value) => isIntegerBetween(value, MIN_GRADE, MAX_GRADE));
  if (!areWordsKnown) {
    return null;
  }
  outcomes.forEach((value) => query.append("outcome", value));
  approvals.forEach((value) => query.append("approval", value));
  grades.forEach((value) => query.append("grade", value));

  // 찾는 말.
  const text = received.get("q");
  if (text !== null) {
    if (text.length > MAX_SEARCH_CHARACTERS) {
      return null;
    }
    query.set("q", text);
  }

  // 기간: 읽을 수 있는 시각만 받고, 표준 모양으로 다시 적습니다.
  for (const name of ["since", "until"] as const) {
    const value = received.get(name);
    if (value === null) {
      continue;
    }
    const time = Date.parse(value);
    if (Number.isNaN(time)) {
      return null;
    }
    query.set(name, new Date(time).toISOString());
  }

  // 건수와 건너뛸 건수.
  const limit = received.get("limit");
  const offset = received.get("offset");
  const isLimitValid = limit === null || isIntegerBetween(limit, 1, MAX_LIMIT);
  const isOffsetValid = offset === null || isIntegerBetween(offset, 0, Number.MAX_SAFE_INTEGER);
  if (!isLimitValid || !isOffsetValid) {
    return null;
  }
  if (limit !== null) {
    query.set("limit", limit);
  }
  if (offset !== null) {
    query.set("offset", offset);
  }
  return query;
}
