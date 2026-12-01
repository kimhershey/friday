/**
 * @file operatingFrame.ts
 * @description 조작 중인 창의 자리(실제 화소)를 이 화면에 그릴 테두리의 자리(CSS 화소)로 옮깁니다.
 * @module features/operating-mark/lib/operatingFrame
 */

import type {
  FrameBox,
  OperatingWindow,
  ScreenView,
} from "@/features/operating-mark/types/operatingMark";

/** 테두리를 창보다 이만큼 바깥에 그립니다(CSS 화소, 시안 Hud). */
export const FRAME_MARGIN = 8;

/** 꼬리표가 테두리 위에 놓이려면 필요한 높이(CSS 화소). */
export const LABEL_HEIGHT = 30;

const EXECUTABLE_SUFFIX = ".exe";

/**
 * 창의 자리를 이 화면의 테두리 자리로 옮깁니다. 화면 밖으로 나간 부분은 잘라 냅니다.
 * @param {OperatingWindow} target - 프라이데이가 다룬 창(실제 화소)
 * @param {ScreenView} view - 이 화면이 모니터의 어디를 얼마의 배율로 그리는지
 * @returns {FrameBox | null} 테두리의 자리. 창이 이 화면에 걸치지 않으면 null(다른 모니터의 창)
 */
export function toFrameBox(target: OperatingWindow, view: ScreenView): FrameBox | null {
  if (view.scale <= 0 || view.width <= 0 || view.height <= 0) {
    return null;
  }
  // 1. 실제 화소를 이 화면의 CSS 화소로 옮기고, 여백만큼 넓힙니다.
  const left = (target.left - view.originX) / view.scale - FRAME_MARGIN;
  const top = (target.top - view.originY) / view.scale - FRAME_MARGIN;
  const right = left + target.width / view.scale + FRAME_MARGIN * 2;
  const bottom = top + target.height / view.scale + FRAME_MARGIN * 2;

  // 2. 화면에 걸친 부분만 남깁니다.
  const shownLeft = Math.max(left, 0);
  const shownTop = Math.max(top, 0);
  const shownRight = Math.min(right, view.width);
  const shownBottom = Math.min(bottom, view.height);
  if (shownRight <= shownLeft || shownBottom <= shownTop) {
    return null;
  }

  return {
    left: Math.round(shownLeft),
    top: Math.round(shownTop),
    width: Math.round(shownRight - shownLeft),
    height: Math.round(shownBottom - shownTop),
    isLabelInside: shownTop < LABEL_HEIGHT,
  };
}

/**
 * 꼬리표에 적을 프로그램의 이름을 다듬습니다. 실행 파일의 확장자는 뺍니다.
 * @param {string} name - 프로그램의 이름(예: "WINWORD.EXE")
 * @returns {string} 화면에 적을 이름
 */
export function displayName(name: string): string {
  const trimmed = name.trim();
  if (trimmed.toLowerCase().endsWith(EXECUTABLE_SUFFIX)) {
    return trimmed.slice(0, -EXECUTABLE_SUFFIX.length);
  }
  return trimmed;
}
