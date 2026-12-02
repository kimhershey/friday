/**
 * @file useScreenView.ts
 * @description 이 브라우저 창이 모니터의 어디를 얼마의 배율로 그리고 있는지 알아보는 훅입니다.
 * @module features/operating-mark/hooks/useScreenView
 *
 * 프라이데이의 화면은 모니터를 가득 덮는 테두리 없는 창으로 뜨므로, 창의 자리가 곧 그리는 영역의 자리입니다.
 * 보통의 브라우저 창에서는 위쪽의 주소 줄만큼을 더해 어림합니다.
 */

"use client";

import { useEffect, useState } from "react";

import type { ScreenView } from "@/features/operating-mark/types/operatingMark";

/**
 * 지금의 창에서 그리는 영역의 자리와 배율을 읽습니다.
 * @returns {ScreenView} 그리는 영역의 자리(실제 화소), 배율, 크기(CSS 화소)
 */
function readScreenView(): ScreenView {
  const scale = window.devicePixelRatio || 1;
  // 창의 위쪽에 붙은 제목 줄과 주소 줄의 높이. 테두리 없는 창에서는 0입니다.
  const topChrome = Math.max(window.outerHeight - window.innerHeight, 0);
  return {
    originX: window.screenX * scale,
    originY: (window.screenY + topChrome) * scale,
    scale,
    width: window.innerWidth,
    height: window.innerHeight,
  };
}

/**
 * 그리는 영역의 자리와 배율을 돌려주고, 창의 크기가 바뀌면 다시 읽습니다.
 * @param {boolean} isActive - 읽을 필요가 있는지. false면 읽지 않습니다.
 * @returns {ScreenView | null} 읽은 값. 아직 읽지 않았으면 null
 */
export function useScreenView(isActive: boolean): ScreenView | null {
  const [view, setView] = useState<ScreenView | null>(null);

  useEffect(() => {
    if (!isActive) {
      return undefined;
    }
    // 표시할 것이 생긴 때와, 창의 크기가 바뀐 때에 다시 읽습니다(창을 옮긴 것은 알림이 없음).
    const update = (): void => setView(readScreenView());
    update();
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, [isActive]);

  return isActive ? view : null;
}
