/**
 * @file chatView.ts
 * @description 대화 판이 보여 줄 시각을 적고, 목록이 맨 아래에 닿아 있는지 셈합니다.
 * @module features/chat/lib/chatView
 */

/** 맨 아래에서 이만큼(px) 안에 있으면 맨 아래를 보고 있는 것으로 칩니다. */
const BOTTOM_SLACK_PX = 48;

/** 굴릴 수 있는 목록의 지금 자리. DOM 요소의 값과 이름이 같습니다. */
export type ScrollMetrics = {
  scrollTop: number;
  clientHeight: number;
  scrollHeight: number;
};

/**
 * 메시지의 시각을 "14:05" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @param {string} locale - 표시 언어
 * @returns {string} 시와 분. 읽을 수 없는 시각이면 빈 글
 */
export function formatClock(isoTime: string, locale: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const formatter = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  return formatter.format(date);
}

/**
 * 날짜를 "2026-12-13" 꼴로 적어 같은 날인지 견줄 수 있게 합니다.
 * @param {Date} date - 시각
 * @param {string} [timeZone] - 시간대. 없으면 이 PC의 시간대
 * @returns {string} 그 시간대에서의 날짜
 */
function dayKeyOf(date: Date, timeZone?: string): string {
  const formatter = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone,
  });
  return formatter.format(date);
}

/**
 * 메시지의 시각을 적습니다. 오늘 것은 "14:05", 다른 날의 것은 날짜를 붙여 "12월 12일 14:05" 꼴입니다.
 * @param {string} isoTime - ISO 8601 시각
 * @param {string} locale - 표시 언어
 * @param {Date} now - 지금
 * @param {string} [timeZone] - 시간대. 없으면 이 PC의 시간대
 * @returns {string} 시각. 읽을 수 없는 시각이면 빈 글
 */
export function formatMessageTime(
  isoTime: string,
  locale: string,
  now: Date,
  timeZone?: string,
): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const clock: Intl.DateTimeFormatOptions = {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone,
  };
  // 오늘의 메시지는 시각만 적습니다.
  const isToday = dayKeyOf(date, timeZone) === dayKeyOf(now, timeZone);
  if (isToday) {
    return new Intl.DateTimeFormat(locale, clock).format(date);
  }
  // 해가 다르면 연도도 붙입니다.
  const isSameYear = dayKeyOf(date, timeZone).slice(0, 4) === dayKeyOf(now, timeZone).slice(0, 4);
  const day: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  if (!isSameYear) {
    day.year = "numeric";
  }
  return new Intl.DateTimeFormat(locale, { ...day, ...clock }).format(date);
}

/**
 * 목록이 맨 아래(가까이)를 보고 있는지 셈합니다.
 * @param {ScrollMetrics} metrics - 목록의 지금 자리
 * @returns {boolean} 맨 아래에서 조금만 떨어져 있으면 true
 */
export function isNearBottom(metrics: ScrollMetrics): boolean {
  const distance = metrics.scrollHeight - metrics.clientHeight - metrics.scrollTop;
  return distance <= BOTTOM_SLACK_PX;
}
