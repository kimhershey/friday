/**
 * @file veil.ts
 * @description 설정 창의 화면 탭이 막의 투명도를 고를 때 쓰는 값과 동작의 모양입니다(UI-12).
 * @module features/settings/types/veil
 */

import type { VeilMode, VeilTransparency } from "@/common/theme/veil";

export type VeilControl = {
  /** 지금 화면에 입힌 막의 투명도(퍼센트) */
  value: VeilTransparency;
  /** 미는 동안 이 화면에만 입혀 봅니다. 저장하지 않습니다. */
  preview: (mode: VeilMode, percent: number) => void;
  /** 손을 뗐을 때 저장합니다. 저장하지 못하면 마지막으로 저장된 값으로 되돌립니다. */
  commit: (mode: VeilMode, percent: number) => void;
};
