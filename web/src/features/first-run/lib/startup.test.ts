/**
 * @file startup.test.ts
 * @description 자동 시작의 상태 읽기, 바꿀 설정 거르기, 줄의 색 고르기를 확인합니다.
 * @module features/first-run/lib/startup.test
 */

import { describe, expect, it } from "vitest";

import {
  parseStartupStatus,
  sanitizeStartupBody,
  toStartupBody,
} from "@/features/first-run/lib/startupParse";
import {
  canSwitch,
  confirmNoteKind,
  isAutostartOff,
  switchTone,
} from "@/features/first-run/lib/startupView";
import type { StartupStatus } from "@/features/first-run/types/startup";

const READY_JSON = {
  availability: "ready",
  autostart: "on",
  wake_timers: "off",
  auto_login: "unknown",
  start_mode: "minimized",
};

const READY: StartupStatus = {
  availability: "ready",
  autostart: "on",
  wakeTimers: "off",
  autoLogin: "unknown",
  startMode: "minimized",
};

describe("parseStartupStatus", () => {
  it("백엔드의 상태를 읽습니다", () => {
    expect(parseStartupStatus(READY_JSON)).toEqual(READY);
  });

  it("모양이 다르면 받지 않습니다", () => {
    expect(parseStartupStatus({ ...READY_JSON, availability: "asleep" })).toBeNull();
    expect(parseStartupStatus({ ...READY_JSON, wake_timers: true })).toBeNull();
    expect(parseStartupStatus({ ...READY_JSON, start_mode: "fullscreen" })).toBeNull();
    expect(parseStartupStatus(null)).toBeNull();
  });
});

describe("toStartupBody", () => {
  it("적은 것만 백엔드의 이름으로 옮깁니다", () => {
    expect(toStartupBody({ wakeTimers: true })).toEqual({ wake_timers: true });
    expect(toStartupBody({ autostart: false, startMode: "maximized" })).toEqual({
      autostart: false,
      start_mode: "maximized",
    });
  });
});

describe("sanitizeStartupBody", () => {
  it("아는 항목만 남깁니다", () => {
    expect(sanitizeStartupBody({ autostart: true, extra: 1 })).toEqual({ autostart: true });
    expect(sanitizeStartupBody({ wake_timers: false, start_mode: "minimized" })).toEqual({
      wake_timers: false,
      start_mode: "minimized",
    });
  });

  it("바꿀 것이 없거나 모양이 다르면 받지 않습니다", () => {
    expect(sanitizeStartupBody({})).toBeNull();
    expect(sanitizeStartupBody({ autostart: "yes" })).toBeNull();
    expect(sanitizeStartupBody({ wake_timers: 1 })).toBeNull();
    expect(sanitizeStartupBody({ start_mode: "fullscreen" })).toBeNull();
  });
});

describe("switchTone", () => {
  it("켜짐은 맞음, 꺼짐은 살펴볼 것, 모름은 흐리게 보입니다", () => {
    expect(switchTone("on")).toBe("ok");
    expect(switchTone("off")).toBe("warn");
    expect(switchTone("unknown")).toBe("muted");
  });
});

describe("canSwitch", () => {
  it("호스트 에이전트가 읽은 값이 있을 때만 바꿀 수 있습니다", () => {
    expect(canSwitch(READY, READY.autostart)).toBe(true);
    expect(canSwitch(READY, READY.autoLogin)).toBe(false);
    expect(canSwitch({ ...READY, availability: "unsupported" }, "on")).toBe(false);
    expect(canSwitch(null, "on")).toBe(false);
  });
});

describe("isAutostartOff", () => {
  it("꺼져 있다고 읽었을 때만 참이다", () => {
    expect(isAutostartOff({ ...READY, autostart: "off" })).toBe(true);
    expect(isAutostartOff(READY)).toBe(false);
    // 읽지 못했으면 꺼졌다고 단정하지 않습니다.
    expect(isAutostartOff({ ...READY, autostart: "unknown" })).toBe(false);
    expect(isAutostartOff(null)).toBe(false);
  });
});

describe("confirmNoteKind", () => {
  it("자동 시작이 꺼졌으면 PC를 켜면 시작한다는 말을 뺀다", () => {
    expect(confirmNoteKind({ ...READY, autostart: "off" })).toBe("noteWithoutAutostart");
  });

  it("자동 시작은 켜졌지만 자동 로그인이 꺼졌으면 로그인한 뒤에 시작한다고 알린다", () => {
    expect(confirmNoteKind({ ...READY, autostart: "on", autoLogin: "off" })).toBe("noteAfterLogin");
  });

  it("자동 로그인이 켜졌거나 읽지 못했으면 전과 같은 안내를 쓴다", () => {
    expect(confirmNoteKind({ ...READY, autostart: "on", autoLogin: "on" })).toBe("note");
    expect(confirmNoteKind({ ...READY, autostart: "on", autoLogin: "unknown" })).toBe("note");
    expect(confirmNoteKind(null)).toBe("note");
  });
});
