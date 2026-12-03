/**
 * @file noticeView.ts
 * @description 알림 판에 보일 값의 계산 — 시각의 표기입니다.
 * @module features/notice/lib/noticeView
 */

/**
 * 시각을 "16:00" 꼴로 적습니다.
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
