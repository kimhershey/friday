/**
 * @file windowPositions.ts
 * @description 떠 있는 창(메뉴와 기능 창)을 끌어 옮긴 자리의 타입입니다(UI-17).
 * @module features/hud/types/windowPositions
 */

import type { WindowPosition } from "@/common/hooks/useWindowDrag";
import type { OpenWindow } from "@/features/hud/types/windows";

/** 자리를 기억하는 창: 메뉴와 기능 창. */
export type FloatingWindowId = Exclude<OpenWindow, null>;

/** 창마다 기억해 둔 자리. 옮긴 적이 없는 창은 들어 있지 않습니다. */
export type WindowPositions = Partial<Record<FloatingWindowId, WindowPosition>>;

/** 창의 자리로 받는 값의 한도(CSS 화소). 백엔드(shared/domain/display.py)의 값과 같습니다. */
export const WINDOW_POSITION_MAX = 20_000;

/** 떠 있는 창 하나에 넘기는 것: 기억해 둔 자리와, 옮긴 자리를 기억하는 동작. */
export type WindowPlacement = {
  /** 기억해 둔 자리. 옮긴 적이 없으면 null(처음 자리에 뜸) */
  saved: WindowPosition | null;
  /** 창을 옮기고 놓았을 때 */
  onSettle: (position: WindowPosition) => void;
};

/** 설정 창에 넘기는 것: 옮긴 창이 있는지와 처음 자리로 되돌리는 동작. */
export type WindowPlacesControl = {
  /** 옮긴 창이 하나라도 있는지 */
  hasMoved: boolean;
  /** 되돌리는 중인지 */
  isResetting: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 모든 창을 처음 자리로 되돌립니다. */
  reset: () => void;
};
