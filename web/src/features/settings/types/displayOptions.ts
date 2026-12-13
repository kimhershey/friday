/**
 * @file displayOptions.ts
 * @description 설정 창의 화면 탭이 다루는 표시 창의 설정(전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함, 마크를 띄울 모니터, 판을 늘 위에 두기)의 모양입니다. 백엔드(backend/app/schemas/display_options.py)와 같습니다.
 * @module features/settings/types/displayOptions
 */

/** 마크와 프라이데이 화면을 띄울 모니터. 모니터가 하나뿐이면 어느 것을 골라도 주 모니터에 띄웁니다. */
export const MARK_MONITORS = ["primary", "second"] as const;

export type MarkMonitor = (typeof MARK_MONITORS)[number];

/** 표시 창의 설정을 볼 수 있는지: 볼 수 있음, 호스트 에이전트가 없음, 호스트 에이전트가 표시 창 없이 돎. */
export const DISPLAY_OPTIONS_AVAILABILITIES = ["ready", "host_offline", "unsupported"] as const;

export type DisplayOptionsAvailability = (typeof DISPLAY_OPTIONS_AVAILABILITIES)[number];

export type DisplayOptions = {
  availability: DisplayOptionsAvailability;
  /** 화면을 독점하는 프로그램(게임, 발표) 위에도 막과 마크를 띄우는지. 볼 수 없으면 null */
  overFullscreen: boolean | null;
  /** 막과 마크의 창이 화면 캡처와 녹화에 찍히는지. 볼 수 없으면 null */
  captureIncluded: boolean | null;
  /** 마크와 프라이데이 화면을 띄울 모니터. 볼 수 없으면 null */
  markMonitor: MarkMonitor | null;
  /** 판과 기능 창을 늘 다른 창 위에 두는지(UX-01). 볼 수 없으면 null */
  panelsOnTop: boolean | null;
};

/** 표시 창의 설정에서 바꿀 항목. 적은 것만 바뀝니다. */
export type DisplayOptionsPatch = {
  overFullscreen?: boolean;
  captureIncluded?: boolean;
  markMonitor?: MarkMonitor;
  panelsOnTop?: boolean;
};
