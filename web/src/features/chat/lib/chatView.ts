/**
 * @file chatView.ts
 * @description 대화 판이 보여 줄 시각을 적습니다.
 * @module features/chat/lib/chatView
 */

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
