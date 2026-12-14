/**
 * @file PanelFoldContext.ts
 * @description 판을 제목 줄만 남기고 접는 동작을 판의 틀(Panel)에 내려 주는 통로입니다(UX-02).
 * @module common/components/panel/PanelFoldContext
 *
 * 판을 따로 띄운 창이 접었는지를 쥐고 내려 줍니다. 내려 주는 것이 없으면 판은 접는 단추를 그리지 않습니다.
 */

"use client";

import { createContext, useContext } from "react";

export type PanelFold = {
  /** 제목 줄만 남기고 접었는지 */
  isFolded: boolean;
  /** 접거나 폅니다. */
  onToggle: () => void;
  /** 단추의 설명: 접기와 펴기 */
  labels: { fold: string; unfold: string };
};

export const PanelFoldContext = createContext<PanelFold | null>(null);

/**
 * 지금 그리는 판을 접는 동작을 읽습니다.
 * @returns {PanelFold | null} 접었는지와 바꾸는 동작. 접을 수 없는 자리면 null
 */
export function usePanelFold(): PanelFold | null {
  return useContext(PanelFoldContext);
}
