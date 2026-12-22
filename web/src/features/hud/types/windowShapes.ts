/**
 * @file windowShapes.ts
 * @description 판마다 따로 띄운 창의 모양(접었는지, 끌어서 바꾼 크기)의 모양입니다(UX-02).
 * @module features/hud/types/windowShapes
 */

import type { FrameSize } from "@/common/lib/frameResize";

/** 창 하나의 모양. 백엔드(backend/app/schemas/window_positions.py의 WindowShape)와 짝을 이룹니다. */
export type WindowShape = {
  /** 제목 줄만 남기고 접었는지 */
  isFolded: boolean;
  /** 넓혀 보는지(대화 판). 다시 켜도 넓혀 둔 채로 뜹니다. */
  isExpanded: boolean;
  /** 끌어서 바꾼 크기(CSS 화소). 바꾼 적이 없으면 null */
  size: FrameSize | null;
};

/** 창의 이름(백엔드의 이름)마다의 모양. 접거나 크기를 바꾼 적이 없는 창은 들어 있지 않습니다. */
export type WindowShapesMap = Readonly<Record<string, WindowShape>>;

/** 따로 띄운 창의 모양과 그것을 바꾸는 동작. */
export type HostedShapes = {
  /** 기억해 둔 모양을 가져왔는지(가져오지 못했어도 true). 그 전에는 창을 띄우지 않습니다. */
  isLoaded: boolean;
  /** 접었거나 크기를 바꾼 창이 하나라도 있는지. 설정 창의 "처음 자리로"를 켤지 정합니다. */
  hasShaped: boolean;
  /** 창 하나의 모양. 바꾼 적이 없으면 처음 모양입니다. */
  shapeOf: (name: string) => WindowShape;
  /** 창을 접거나 폅니다. */
  setFolded: (name: string, isFolded: boolean) => void;
  /** 끌어서 바꾼 크기를 기억합니다. */
  resize: (name: string, size: FrameSize) => void;
  /** 창을 넓혀 보거나 처음 크기로 되돌립니다. */
  setExpanded: (name: string, isExpanded: boolean) => void;
};
