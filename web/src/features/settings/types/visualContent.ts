/**
 * @file visualContent.ts
 * @description 설정 창의 화면 탭이 다루는 "눈으로 봐야 할 내용이 생기면" 할 일의 모양입니다(UI-12). 백엔드(shared/domain/display.py의 VisualContentAction)와 같습니다.
 * @module features/settings/types/visualContent
 */

/** 말로 주고받다가 눈으로 봐야 할 내용이 생겼을 때 할 일: 최대화 모드로 바꿔 보여 줌, 모드는 두고 말로 알림. */
export const VISUAL_CONTENT_ACTIONS = ["maximize", "announce"] as const;

export type VisualContentAction = (typeof VISUAL_CONTENT_ACTIONS)[number];

/** 고른 할 일과 그것을 바꾸는 동작. */
export type VisualContentControl = {
  /** 지금 고른 할 일. 아직 받지 못했으면 null */
  action: VisualContentAction | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 할 일을 바꿔 저장합니다. */
  change: (action: VisualContentAction) => void;
};
