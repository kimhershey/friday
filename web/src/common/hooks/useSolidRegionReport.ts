/**
 * @file useSolidRegionReport.ts
 * @description 화면에서 입력을 받는 자리를 살펴, 바뀔 때마다 창을 띄운 쪽에 알리는 훅입니다(UI-15).
 * @module common/hooks/useSolidRegionReport
 *
 * 호스트 에이전트의 창 안에서만 일합니다. 브라우저로 연 화면에는 알릴 곳이 없어 아무것도 하지 않습니다.
 * 창을 띄운 쪽은 한동안 소식이 없으면 화면이 멈춘 것으로 보고 창 전체가 입력을 받게 하므로, 바뀐 것이 없어도
 * 간격을 두고 다시 알립니다.
 */

"use client";

import { useEffect } from "react";

import {
  measureSolidRects,
  readSolidRegionSink,
  solidReportKey,
  type SolidReport,
} from "@/common/lib/solidRegions";

/** 입력을 받는 자리를 살피는 간격(ms). 창을 열거나 옮긴 뒤 이 안에 알립니다. */
const WATCH_INTERVAL_MS = 100;

/** 바뀐 것이 없어도 다시 알리는 간격(ms). 창을 띄운 쪽이 믿는 시간(5초)보다 짧아야 합니다. */
const REPEAT_INTERVAL_MS = 1000;

/**
 * 입력을 받는 자리를 창을 띄운 쪽에 알립니다.
 * @param {boolean} isEnabled - 호스트 에이전트의 창 안에 그리는 화면인지
 * @returns {void}
 */
export function useSolidRegionReport(isEnabled: boolean): void {
  useEffect(() => {
    if (!isEnabled) {
      return undefined;
    }
    let lastKey: string | null = null;
    let lastSentAt = 0;

    /** 지금의 자리를 재어, 바뀌었거나 알린 지 오래됐으면 알립니다. */
    const report = (): void => {
      // 1) 알릴 곳은 화면이 열린 뒤에 생기므로 그때그때 찾습니다.
      const sink = readSolidRegionSink(window);
      if (sink === null) {
        return;
      }

      // 2) 지금의 자리를 잽니다.
      const viewport = { width: window.innerWidth, height: window.innerHeight };
      const content: SolidReport = {
        scale: window.devicePixelRatio,
        rects: measureSolidRects(document, viewport),
      };

      // 3) 앞서 알린 것과 같고 알린 지 얼마 안 됐으면 넘어갑니다.
      const key = solidReportKey(content);
      const now = performance.now();
      const isRepeatDue = now - lastSentAt >= REPEAT_INTERVAL_MS;
      if (key === lastKey && !isRepeatDue) {
        return;
      }
      lastKey = key;
      lastSentAt = now;
      // 알리지 못했으면 다음 차례에 다시 알립니다.
      sink(content).catch(() => {
        lastKey = null;
      });
    };

    // 감춰 둔 동안에는 브라우저가 간격을 늘리므로, 다시 보일 때 바로 한 번 알립니다.
    const timer = window.setInterval(report, WATCH_INTERVAL_MS);
    document.addEventListener("visibilitychange", report);
    window.addEventListener("pywebviewready", report);
    report();

    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", report);
      window.removeEventListener("pywebviewready", report);
    };
  }, [isEnabled]);
}
