/**
 * @file hotkeys.ts
 * @description 설정 창의 단축키 탭(UI-19)이 다루는 값의 모양입니다. 백엔드(backend/app/schemas/hotkeys.py)와 같습니다.
 * @module features/settings/types/hotkeys
 */

/** 단축키로 시키는 일: 부르기, 음소거 켜고 끄기, 긴급 정지, 화면 모드 바꾸기, 판 비켜 두기. */
export const HOTKEY_ACTIONS = ["call", "mute", "stop", "screen_mode", "panels"] as const;

export type HotkeyAction = (typeof HOTKEY_ACTIONS)[number];

/** 전역 단축키를 볼 수 있는지: 볼 수 있음, 호스트 에이전트가 없음, 호스트 에이전트가 단축키를 쓸 수 없음. */
export const HOTKEYS_AVAILABILITIES = ["ready", "host_offline", "unsupported"] as const;

export type HotkeysAvailability = (typeof HOTKEYS_AVAILABILITIES)[number];

export type Hotkey = {
  action: HotkeyAction;
  /** 지금의 키 조합("ctrl+alt+m"). 두지 않았으면 빈 글 */
  keys: string;
  /** 눌리면 듣는지. 다른 프로그램이 쓰는 키면 false */
  isRegistered: boolean;
};

export type HotkeysStatus = {
  availability: HotkeysAvailability;
  hotkeys: Hotkey[];
};

/** 바꿀 단축키 하나. 키가 빈 글이면 그 일의 단축키를 없앱니다. */
export type HotkeyChange = {
  action: HotkeyAction;
  keys: string;
};
