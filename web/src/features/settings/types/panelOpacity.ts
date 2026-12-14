/**
 * @file panelOpacity.ts
 * @description 설정 창의 화면 탭이 판의 바탕 진하기를 고를 때 쓰는 값과 동작의 모양입니다(UX-01).
 * @module features/settings/types/panelOpacity
 */

export type PanelOpacityControl = {
  /** 지금 화면에 입힌 판의 바탕 진하기(퍼센트). 고른 적이 없으면 테마가 정한 값입니다. */
  value: number;
  /** 미는 동안 이 화면에만 입혀 봅니다. 저장하지 않습니다. */
  preview: (percent: number) => void;
  /** 손을 뗐을 때 저장합니다. 저장하지 못하면 마지막으로 저장된 값으로 되돌립니다. */
  commit: (percent: number) => void;
};
