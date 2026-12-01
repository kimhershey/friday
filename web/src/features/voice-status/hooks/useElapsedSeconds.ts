/**
 * @file useElapsedSeconds.ts
 * @description 시작한 시각부터 지난 시간을 1초마다 다시 세어 주는 훅입니다(AG-02).
 * @module features/voice-status/hooks/useElapsedSeconds
 */

"use client";

import { useEffect, useState } from "react";

import { elapsedSeconds } from "@/features/voice-status/lib/workElapsed";

const TICK_MS = 1000;

/**
 * 시작한 시각부터 지금까지 지난 시간을 초로 돌려주고, 1초마다 새로 셉니다.
 * @param {string} startedAt - 시작한 시각(ISO 8601)
 * @returns {number} 지난 시간(초)
 */
export function useElapsedSeconds(startedAt: string): number {
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    // 시작한 시각이 바뀌면 바로 한 번 맞추고, 그 뒤로 1초마다 다시 셉니다.
    const tick = (): void => setNowMs(Date.now());
    const timer = window.setInterval(tick, TICK_MS);
    return () => window.clearInterval(timer);
  }, [startedAt]);

  return elapsedSeconds(startedAt, nowMs);
}
