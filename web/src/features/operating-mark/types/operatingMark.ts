/**
 * @file operatingMark.ts
 * @description 조작 중인 창의 표시(UI-16)의 타입 — 프라이데이가 방금 다룬 창과, 그것을 그릴 화면의 자리입니다.
 * @module features/operating-mark/types/operatingMark
 *
 * 창의 자리는 백엔드(backend/app/schemas/voice_status.py)가 보내는 그대로, 모든 모니터를 잇는
 * 하나의 좌표계의 실제 화소입니다.
 */

/** 상태 스트림의 사건 이름. 백엔드와 같습니다. */
export const OPERATING_EVENT = "operating";

/** 프라이데이가 방금 다룬 창. */
export type OperatingWindow = {
  /** 창을 가진 프로그램의 이름 */
  name: string;
  /** 왼쪽 가장자리(실제 화소) */
  left: number;
  /** 위쪽 가장자리(실제 화소) */
  top: number;
  /** 너비(실제 화소) */
  width: number;
  /** 높이(실제 화소) */
  height: number;
};

/** 이 브라우저 창이 모니터의 어디를 얼마의 배율로 그리고 있는지. */
export type ScreenView = {
  /** 그리는 영역의 왼쪽 위가 놓인 자리(실제 화소) */
  originX: number;
  originY: number;
  /** CSS 화소 하나가 실제 화소 몇 개인지 */
  scale: number;
  /** 그리는 영역의 크기(CSS 화소) */
  width: number;
  height: number;
};

/** 화면에 그릴 테두리의 자리(CSS 화소). */
export type FrameBox = {
  left: number;
  top: number;
  width: number;
  height: number;
  /** 꼬리표를 테두리 위가 아니라 안쪽에 둘지(위에 자리가 없을 때) */
  isLabelInside: boolean;
};
