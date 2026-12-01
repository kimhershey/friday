/**
 * @file approvalView.ts
 * @description 승인 판에 보일 값의 계산 — 남은 시간과 그 표기, 요청한 때의 표기입니다.
 * @module features/approval/lib/approvalView
 */

const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;

/**
 * 승인 요청이 취소되기까지 남은 시간을 셉니다.
 * @param {number} expiresAtMs - 취소되는 때(ms, 서버 시각)
 * @param {number} nowMs - 지금 이 화면의 시각(ms)
 * @param {number} clockOffsetMs - 서버 시각에서 이 화면의 시각을 뺀 값(ms)
 * @returns {number} 남은 시간(초, 올림). 지났으면 0
 */
export function remainingSeconds(expiresAtMs: number, nowMs: number, clockOffsetMs: number): number {
  const remainingMs = expiresAtMs - (nowMs + clockOffsetMs);
  return Math.max(0, Math.ceil(remainingMs / MS_PER_SECOND));
}

/**
 * 남은 시간을 분:초로 적습니다.
 * @param {number} seconds - 남은 시간(초)
 * @returns {string} "00:42" 같은 표기
 */
export function formatRemaining(seconds: number): string {
  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  const rest = seconds % SECONDS_PER_MINUTE;
  return `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
}

/**
 * 요청한 때를 "14:04" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @param {string} locale - 표시 언어
 * @returns {string} 시와 분. 읽을 수 없는 시각이면 빈 글
 */
export function formatRequestTime(isoTime: string, locale: string): string {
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
