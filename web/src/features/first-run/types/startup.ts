/**
 * @file startup.ts
 * @description 첫 설정의 "자동 시작" 단계(UI-18)가 다루는 값의 모양입니다. 백엔드(backend/app/schemas/startup.py)와 같습니다.
 * @module features/first-run/types/startup
 */

import type { ScreenMode } from "@/features/voice-status/types/voiceStatus";

/** Windows의 설정을 볼 수 있는지: 볼 수 있음, 호스트 에이전트가 없음, 호스트 에이전트가 Windows가 아님. */
export const STARTUP_AVAILABILITIES = ["ready", "host_offline", "unsupported"] as const;

export type StartupAvailability = (typeof STARTUP_AVAILABILITIES)[number];

/** 켜고 끄는 설정 하나의 지금 상태: 켜짐, 꺼짐, 읽지 못함. */
export const SWITCH_STATES = ["on", "off", "unknown"] as const;

export type SwitchState = (typeof SWITCH_STATES)[number];

export type StartupStatus = {
  availability: StartupAvailability;
  /** 로그온하면 프라이데이를 시작하는 작업이 등록돼 있는지 */
  autostart: SwitchState;
  /** 전원 설정의 깨우기 타이머가 "사용"인지 */
  wakeTimers: SwitchState;
  /** Windows의 자동 로그인이 켜져 있는지. 프라이데이는 바꾸지 않습니다. */
  autoLogin: SwitchState;
  /** 첫 설정을 마친 뒤, 프라이데이가 시작할 때의 화면 모드 */
  startMode: ScreenMode;
};

/** 바꿀 설정. 적지 않은 것은 그대로 둡니다. */
export type StartupPatch = {
  autostart?: boolean;
  wakeTimers?: boolean;
  startMode?: ScreenMode;
};
