/**
 * @file useAvailableScreen.ts
 * @description 창이 놓인 모니터에서 쓸 수 있는 자리(작업 표시줄을 뺀 크기)를 읽는 훅입니다.
 * @module common/hooks/useAvailableScreen
 *
 * 판을 따로 띄운 창은 판만큼만 차지하므로, 창의 크기(vh, vw)로는 화면의 크기를 알 수 없습니다(UX-01~03).
 * 그래서 내용의 높이 한도를 모니터의 크기에서 셉니다. 창을 다른 모니터로 옮기면 다시 읽습니다.
 */

"use client";

import { useMemo, useSyncExternalStore } from "react";

import { HOST_EVENT } from "@/common/lib/hostWindow";

/** 쓸 수 있는 자리의 크기(CSS 화소). */
export type ScreenArea = {
  width: number;
  height: number;
};

/** 서버에서 그릴 때와 크기를 읽지 못할 때 쓰는 크기. 시안의 화면(1600x900)입니다. */
const FALLBACK_AREA = "1600x900";

/**
 * 모니터가 바뀌었을 수 있는 때를 듣습니다.
 * @param {() => void} onChange - 다시 읽어야 할 때
 * @returns {() => void} 그만 듣는 함수
 */
function subscribe(onChange: () => void): () => void {
  window.addEventListener("resize", onChange);
  // 창을 띄운 쪽이 창을 옮겼다고 알릴 때(다른 모니터일 수 있음).
  window.addEventListener(HOST_EVENT, onChange);
  return () => {
    window.removeEventListener("resize", onChange);
    window.removeEventListener(HOST_EVENT, onChange);
  };
}

/** 지금의 크기를 견줄 수 있는 글로 읽습니다. */
function readArea(): string {
  const { availWidth, availHeight } = window.screen;
  if (availWidth <= 0 || availHeight <= 0) {
    return FALLBACK_AREA;
  }
  return `${availWidth}x${availHeight}`;
}

/**
 * 창이 놓인 모니터에서 쓸 수 있는 자리의 크기를 돌려줍니다.
 * @returns {ScreenArea} 너비와 높이(CSS 화소)
 */
export function useAvailableScreen(): ScreenArea {
  const area = useSyncExternalStore(subscribe, readArea, () => FALLBACK_AREA);

  return useMemo<ScreenArea>(() => {
    const [width, height] = area.split("x").map(Number);
    return { width, height };
  }, [area]);
}
