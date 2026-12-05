/**
 * @file hotkeys.test.ts
 * @description 단축키의 상태 읽기, 누른 키를 키 조합의 글로 바꾸기, 화면에 보일 모양으로 적기를 확인합니다.
 * @module features/settings/lib/hotkeys.test
 */

import { describe, expect, it } from "vitest";

import {
  canRemoveHotkey,
  comboFromPressedKey,
  formatKeyCombo,
  parseHotkeysStatus,
  sanitizeHotkeyChange,
  type PressedKey,
} from "@/features/settings/lib/hotkeys";

/**
 * 누른 키 하나를 만듭니다. 적지 않은 보조 키는 누르지 않은 것으로 둡니다.
 * @param {string} code - 키의 자리
 * @param {Partial<PressedKey>} held - 함께 누른 보조 키
 * @returns {PressedKey} 누른 키
 */
function press(code: string, held: Partial<PressedKey> = {}): PressedKey {
  return { code, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...held };
}

describe("parseHotkeysStatus", () => {
  it("일마다의 단축키를 읽습니다", () => {
    const status = parseHotkeysStatus({
      availability: "ready",
      hotkeys: [
        { action: "mute", keys: "ctrl+alt+m", is_registered: true },
        { action: "call", keys: "", is_registered: false },
      ],
    });

    expect(status).toEqual({
      availability: "ready",
      hotkeys: [
        { action: "mute", keys: "ctrl+alt+m", isRegistered: true },
        { action: "call", keys: "", isRegistered: false },
      ],
    });
  });

  it("호스트 에이전트가 없으면 빈 목록입니다", () => {
    expect(parseHotkeysStatus({ availability: "host_offline", hotkeys: [] })).toEqual({
      availability: "host_offline",
      hotkeys: [],
    });
  });

  it("모양이 다르면 받지 않습니다", () => {
    expect(parseHotkeysStatus(null)).toBeNull();
    expect(parseHotkeysStatus({ availability: "later", hotkeys: [] })).toBeNull();
    expect(parseHotkeysStatus({ availability: "ready" })).toBeNull();
    expect(
      parseHotkeysStatus({
        availability: "ready",
        hotkeys: [{ action: "menu", keys: "ctrl+alt+k", is_registered: true }],
      }),
    ).toBeNull();
    expect(
      parseHotkeysStatus({
        availability: "ready",
        hotkeys: [{ action: "mute", keys: "ctrl+alt+m" }],
      }),
    ).toBeNull();
  });
});

describe("sanitizeHotkeyChange", () => {
  it("아는 항목만 남깁니다", () => {
    expect(sanitizeHotkeyChange({ action: "stop", keys: "ctrl+alt+q", extra: 1 })).toEqual({
      action: "stop",
      keys: "ctrl+alt+q",
    });
    expect(sanitizeHotkeyChange({ action: "call", keys: "" })).toEqual({
      action: "call",
      keys: "",
    });
  });

  it("모르는 일, 글이 아닌 키, 너무 긴 글은 받지 않습니다", () => {
    expect(sanitizeHotkeyChange({ action: "menu", keys: "ctrl+alt+k" })).toBeNull();
    expect(sanitizeHotkeyChange({ action: "mute", keys: 3 })).toBeNull();
    expect(sanitizeHotkeyChange({ action: "mute" })).toBeNull();
    expect(sanitizeHotkeyChange({ action: "mute", keys: "a".repeat(41) })).toBeNull();
  });
});

describe("comboFromPressedKey", () => {
  it("보조 키와 글자를 정해진 순서의 글로 적습니다", () => {
    const pressed = press("KeyM", { altKey: true, ctrlKey: true });

    expect(comboFromPressedKey(pressed)).toEqual({ kind: "combo", keys: "ctrl+alt+m" });
  });

  it("숫자, 기능 키, 이름이 있는 키를 읽습니다", () => {
    expect(comboFromPressedKey(press("Digit1", { ctrlKey: true, shiftKey: true }))).toEqual({
      kind: "combo",
      keys: "ctrl+shift+1",
    });
    expect(comboFromPressedKey(press("F12", { altKey: true }))).toEqual({
      kind: "combo",
      keys: "alt+f12",
    });
    expect(comboFromPressedKey(press("Backspace", { ctrlKey: true, altKey: true }))).toEqual({
      kind: "combo",
      keys: "ctrl+alt+backspace",
    });
    expect(comboFromPressedKey(press("ArrowUp", { metaKey: true }))).toEqual({
      kind: "combo",
      keys: "win+up",
    });
    expect(comboFromPressedKey(press("PageDown", { ctrlKey: true }))).toEqual({
      kind: "combo",
      keys: "ctrl+pagedown",
    });
  });

  it("보조 키만 눌렀으면 키를 더 기다립니다", () => {
    expect(comboFromPressedKey(press("ControlLeft", { ctrlKey: true }))).toEqual({
      kind: "modifier_only",
    });
    expect(comboFromPressedKey(press("AltRight", { altKey: true }))).toEqual({
      kind: "modifier_only",
    });
    expect(comboFromPressedKey(press("MetaLeft", { metaKey: true }))).toEqual({
      kind: "modifier_only",
    });
  });

  it("보조 키 없이 누른 키는 조합이 아닙니다", () => {
    expect(comboFromPressedKey(press("KeyM"))).toEqual({ kind: "needs_modifier" });
  });

  it("단축키에 쓸 수 없는 키를 가려냅니다", () => {
    expect(comboFromPressedKey(press("Minus", { ctrlKey: true }))).toEqual({ kind: "unsupported" });
    expect(comboFromPressedKey(press("F13", { ctrlKey: true }))).toEqual({ kind: "unsupported" });
    expect(comboFromPressedKey(press("Numpad1", { ctrlKey: true }))).toEqual({
      kind: "unsupported",
    });
  });
});

describe("formatKeyCombo", () => {
  it("자판에 적힌 이름으로 적습니다", () => {
    expect(formatKeyCombo("ctrl+alt+m")).toBe("Ctrl + Alt + M");
    expect(formatKeyCombo("ctrl+alt+backspace")).toBe("Ctrl + Alt + Backspace");
    expect(formatKeyCombo("win+shift+f5")).toBe("Win + Shift + F5");
    expect(formatKeyCombo("ctrl+pagedown")).toBe("Ctrl + Page Down");
    expect(formatKeyCombo("alt+up")).toBe("Alt + ↑");
  });

  it("단축키가 없으면 빈 글입니다", () => {
    expect(formatKeyCombo("")).toBe("");
  });
});

describe("canRemoveHotkey", () => {
  it("긴급 정지와 이미 없는 단축키는 없앨 수 없습니다", () => {
    expect(canRemoveHotkey({ action: "mute", keys: "ctrl+alt+m", isRegistered: true })).toBe(true);
    expect(canRemoveHotkey({ action: "stop", keys: "ctrl+alt+q", isRegistered: true })).toBe(false);
    expect(canRemoveHotkey({ action: "call", keys: "", isRegistered: false })).toBe(false);
  });
});
