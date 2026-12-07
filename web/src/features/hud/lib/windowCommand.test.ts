/**
 * @file windowCommand.test.ts
 * @description 말로 기능 창을 열고 닫으라는 알림을 읽고, 떠 있을 창을 정하는 계산을 확인합니다(UI-17).
 * @module features/hud/lib/windowCommand.test
 */

import { describe, expect, it } from "vitest";

import { applyWindowCommand, parseWindowCommand } from "@/features/hud/lib/windowCommand";

describe("parseWindowCommand", () => {
  it("백엔드가 부르는 이름을 이 화면의 창 이름으로 읽는다", () => {
    expect(parseWindowCommand({ window: "settings" })).toEqual({ window: "settings" });
    expect(parseWindowCommand({ window: "training_data" })).toEqual({ window: "trainingData" });
    expect(parseWindowCommand({ window: "jobs" })).toEqual({ window: "jobs" });
  });

  it("이름이 비어 있으면 닫으라는 뜻으로 읽는다", () => {
    expect(parseWindowCommand({ window: null })).toEqual({ window: null });
  });

  it("모르는 창과 아직 열 수 없는 창, 모양이 다른 알림은 받지 않는다", () => {
    expect(parseWindowCommand({ window: "unknown" })).toBeNull();
    expect(parseWindowCommand({ window: "gesture" })).toBeNull();
    expect(parseWindowCommand({ window: "toString" })).toBeNull();
    expect(parseWindowCommand({ window: 3 })).toBeNull();
    expect(parseWindowCommand({})).toBeNull();
    expect(parseWindowCommand(null)).toBeNull();
  });
});

describe("applyWindowCommand", () => {
  it("열라는 알림은 떠 있던 창이나 메뉴를 그 창으로 바꾼다", () => {
    expect(applyWindowCommand(null, { window: "settings" })).toBe("settings");
    expect(applyWindowCommand("menu", { window: "schedules" })).toBe("schedules");
    expect(applyWindowCommand("models", { window: "memory" })).toBe("memory");
  });

  it("닫으라는 알림은 기능 창만 닫고 메뉴는 그대로 둔다", () => {
    expect(applyWindowCommand("settings", { window: null })).toBeNull();
    expect(applyWindowCommand(null, { window: null })).toBeNull();
    expect(applyWindowCommand("menu", { window: null })).toBe("menu");
  });
});
