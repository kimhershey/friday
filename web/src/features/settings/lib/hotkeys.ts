/**
 * @file hotkeys.ts
 * @description 단축키의 상태를 읽고, 누른 키를 키 조합의 글("ctrl+alt+m")로 바꾸고, 그 글을 화면에 보일 모양으로 적습니다.
 * @module features/settings/lib/hotkeys
 *
 * 키 조합의 글은 백엔드와 호스트 에이전트가 쓰는 것(shared/domain/hotkey.py)과 같습니다.
 */

import { isRecord } from "@/common/lib/apiError";
import {
  HOTKEY_ACTIONS,
  HOTKEYS_AVAILABILITIES,
  type Hotkey,
  type HotkeyAction,
  type HotkeyChange,
  type HotkeysAvailability,
  type HotkeysStatus,
} from "@/features/settings/types/hotkeys";

/** 키 조합의 글이 가질 수 있는 가장 긴 길이. */
const KEY_COMBO_MAX_CHARACTERS = 40;

/** 조합에 적는 보조 키의 순서. */
const MODIFIER_ORDER = ["ctrl", "alt", "shift", "win"] as const;

type Modifier = (typeof MODIFIER_ORDER)[number];

/** 자판에 적힌 보조 키의 이름. 언어에 따라 바뀌지 않습니다. */
const MODIFIER_LEGENDS: Record<Modifier, string> = {
  ctrl: "Ctrl",
  alt: "Alt",
  shift: "Shift",
  win: "Win",
};

/** 브라우저가 알려 주는 키의 자리(KeyboardEvent.code)와 키 조합에 적는 이름. */
const NAMED_KEY_CODES: Record<string, string> = {
  Backspace: "backspace",
  Delete: "delete",
  End: "end",
  Enter: "enter",
  Escape: "escape",
  Home: "home",
  Insert: "insert",
  PageDown: "pagedown",
  PageUp: "pageup",
  Space: "space",
  Tab: "tab",
  ArrowUp: "up",
  ArrowDown: "down",
  ArrowLeft: "left",
  ArrowRight: "right",
};

/** 자판에 적힌 키의 이름. 언어에 따라 바뀌지 않습니다. */
const NAMED_KEY_LEGENDS: Record<string, string> = {
  backspace: "Backspace",
  delete: "Delete",
  end: "End",
  enter: "Enter",
  escape: "Esc",
  home: "Home",
  insert: "Insert",
  pagedown: "Page Down",
  pageup: "Page Up",
  space: "Space",
  tab: "Tab",
  up: "↑",
  down: "↓",
  left: "←",
  right: "→",
};

/** 보조 키 자체의 자리. 이것만 눌렀으면 아직 조합이 아닙니다. */
const MODIFIER_CODE = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/;
const LETTER_CODE = /^Key([A-Z])$/;
const DIGIT_CODE = /^Digit([0-9])$/;
const FUNCTION_CODE = /^F([1-9]|1[0-2])$/;

/** 누른 키에서 읽는 것. 브라우저의 KeyboardEvent가 이 모양입니다. */
export type PressedKey = {
  code: string;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  metaKey: boolean;
};

/** 누른 키를 읽은 결과: 조합이 됨, 보조 키만 누름, 보조 키가 없음, 쓸 수 없는 키. */
export type PressedCombo =
  | { kind: "combo"; keys: string }
  | { kind: "modifier_only" }
  | { kind: "needs_modifier" }
  | { kind: "unsupported" };

/**
 * 값이 단축키로 시키는 일의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isAction(value: unknown): value is HotkeyAction {
  return HOTKEY_ACTIONS.some((action) => action === value);
}

/**
 * 값이 단축키를 볼 수 있는지의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 아는 이름이면 true
 */
function isAvailability(value: unknown): value is HotkeysAvailability {
  return HOTKEYS_AVAILABILITIES.some((availability) => availability === value);
}

/**
 * 단축키 하나를 읽습니다.
 * @param {unknown} data - 단축키 하나의 JSON
 * @returns {Hotkey | null} 읽은 단축키. 모양이 다르면 null
 */
function parseHotkey(data: unknown): Hotkey | null {
  if (!isRecord(data)) {
    return null;
  }
  const { action, keys } = data;
  const isRegistered = data.is_registered;
  if (!isAction(action) || typeof keys !== "string" || typeof isRegistered !== "boolean") {
    return null;
  }
  return { action, keys, isRegistered };
}

/**
 * 백엔드가 준 단축키의 상태를 읽습니다.
 * @param {unknown} data - 상태의 JSON
 * @returns {HotkeysStatus | null} 읽은 상태. 모양이 다르면 null
 */
export function parseHotkeysStatus(data: unknown): HotkeysStatus | null {
  if (!isRecord(data) || !isAvailability(data.availability) || !Array.isArray(data.hotkeys)) {
    return null;
  }
  const hotkeys: Hotkey[] = [];
  for (const item of data.hotkeys) {
    const hotkey = parseHotkey(item);
    if (hotkey === null) {
      return null;
    }
    hotkeys.push(hotkey);
  }
  return { availability: data.availability, hotkeys };
}

/**
 * 브라우저가 보낸 바꿀 단축키에서 아는 항목만 남깁니다. 키 조합은 백엔드가 다시 확인합니다.
 * @param {Record<string, unknown>} body - 요청의 JSON
 * @returns {HotkeyChange | null} 걸러 낸 요청. 모양이 다르면 null
 */
export function sanitizeHotkeyChange(body: Record<string, unknown>): HotkeyChange | null {
  const { action, keys } = body;
  if (!isAction(action) || typeof keys !== "string") {
    return null;
  }
  if (keys.length > KEY_COMBO_MAX_CHARACTERS) {
    return null;
  }
  return { action, keys };
}

/**
 * 키의 자리(KeyboardEvent.code)를 키 조합에 적는 이름으로 바꿉니다.
 * @param {string} code - 키의 자리
 * @returns {string | null} 키의 이름. 단축키에 쓸 수 없는 키면 null
 */
function keyNameOf(code: string): string | null {
  // 글자와 숫자는 자판의 자리로 읽습니다. Alt나 Shift와 함께 눌러도 같은 이름이 됩니다.
  const letter = LETTER_CODE.exec(code);
  if (letter !== null) {
    return letter[1].toLowerCase();
  }
  const digit = DIGIT_CODE.exec(code);
  if (digit !== null) {
    return digit[1];
  }
  if (FUNCTION_CODE.test(code)) {
    return code.toLowerCase();
  }
  return NAMED_KEY_CODES[code] ?? null;
}

/**
 * 누른 키를 키 조합의 글로 바꿉니다.
 * @param {PressedKey} pressed - 누른 키와 함께 누르고 있는 보조 키
 * @returns {PressedCombo} 조합의 글, 또는 조합이 되지 못한 까닭
 */
export function comboFromPressedKey(pressed: PressedKey): PressedCombo {
  // 1) 보조 키만 눌렀으면 키를 더 기다립니다.
  if (MODIFIER_CODE.test(pressed.code)) {
    return { kind: "modifier_only" };
  }

  // 2) 단축키에 쓸 수 있는 키인지 봅니다.
  const key = keyNameOf(pressed.code);
  if (key === null) {
    return { kind: "unsupported" };
  }

  // 3) 보조 키 없이 키 하나만 쓰면 평소의 입력을 가로채게 됩니다.
  const held: Record<Modifier, boolean> = {
    ctrl: pressed.ctrlKey,
    alt: pressed.altKey,
    shift: pressed.shiftKey,
    win: pressed.metaKey,
  };
  const modifiers = MODIFIER_ORDER.filter((modifier) => held[modifier]);
  if (modifiers.length === 0) {
    return { kind: "needs_modifier" };
  }
  return { kind: "combo", keys: [...modifiers, key].join("+") };
}

/**
 * 키 조합의 글을 화면에 보일 모양으로 적습니다.
 * @param {string} keys - 키 조합의 글("ctrl+alt+m")
 * @returns {string} "Ctrl + Alt + M" 같은 글. 빈 글이면 빈 글
 */
export function formatKeyCombo(keys: string): string {
  if (keys === "") {
    return "";
  }
  const legends = keys.split("+").map((name) => {
    const modifier = MODIFIER_ORDER.find((candidate) => candidate === name);
    if (modifier !== undefined) {
      return MODIFIER_LEGENDS[modifier];
    }
    return NAMED_KEY_LEGENDS[name] ?? name.toUpperCase();
  });
  return legends.join(" + ");
}

/**
 * 그 일의 단축키를 없앨 수 있는지 봅니다. 긴급 정지는 비워 둘 수 없습니다.
 * @param {Hotkey} hotkey - 단축키 하나
 * @returns {boolean} 없앨 수 있으면 true
 */
export function canRemoveHotkey(hotkey: Hotkey): boolean {
  return hotkey.action !== "stop" && hotkey.keys !== "";
}
