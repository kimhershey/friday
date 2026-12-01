/**
 * @file workElapsed.ts
 * @description 수행하는 일이 시작한 뒤로 지난 시간을 세는 계산입니다(AG-02).
 * @module features/voice-status/lib/workElapsed
 */

/** 이 시간(초)이 지난 뒤부터 지난 시간을 화면에 적습니다. */
export const WORK_ELAPSED_AFTER_SECONDS = 5;

const MILLISECONDS = 1000;

/**
 * 시작한 시각부터 지금까지 지난 시간을 초로 셉니다.
 * @param {string} startedAt - 시작한 시각(ISO 8601)
 * @param {number} nowMs - 지금 시각(Date.now()의 ms)
 * @returns {number} 지난 시간(초, 내림). 시각을 읽지 못했거나 시계가 어긋나 음수면 0
 */
export function elapsedSeconds(startedAt: string, nowMs: number): number {
  const startedMs = Date.parse(startedAt);
  if (Number.isNaN(startedMs)) {
    return 0;
  }
  return Math.max(0, Math.floor((nowMs - startedMs) / MILLISECONDS));
}

/**
 * 지난 시간을 화면에 적을 만큼 오래 걸렸는지 봅니다.
 * @param {number} seconds - 지난 시간(초)
 * @returns {boolean} 적으면 true
 */
export function isElapsedShown(seconds: number): boolean {
  return seconds >= WORK_ELAPSED_AFTER_SECONDS;
}
