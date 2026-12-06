/**
 * @file windowPositions.test.ts
 * @description 떠 있는 창을 옮긴 자리의 읽기와 거르기 — 받은 값의 모양, 창 이름의 짝, 기억할 값으로 맞추기를 확인합니다.
 * @module features/hud/lib/windowPositions.test
 */

import { describe, expect, it } from "vitest";

import {
  isWindowName,
  parseWindowPosition,
  parseWindowPositions,
  toStoredPosition,
  toWindowName,
} from "@/features/hud/lib/windowPositions";
import { AVAILABLE_WINDOWS } from "@/features/hud/types/windows";

describe("parseWindowPositions", () => {
  it("reads the places by this screen's window names", () => {
    const raw = {
      positions: {
        menu: { x: 0, y: 300 },
        training_data: { x: 40, y: 80 },
        settings: { x: 480, y: 16 },
      },
    };

    expect(parseWindowPositions(raw)).toEqual({
      menu: { x: 0, y: 300 },
      trainingData: { x: 40, y: 80 },
      settings: { x: 480, y: 16 },
    });
  });

  it("reads no places when nothing was moved", () => {
    expect(parseWindowPositions({ positions: {} })).toEqual({});
  });

  it("skips a window this screen does not know", () => {
    const raw = { positions: { hologram: { x: 1, y: 2 }, menu: { x: 3, y: 4 } } };

    expect(parseWindowPositions(raw)).toEqual({ menu: { x: 3, y: 4 } });
  });

  it.each([
    ["no positions", {}],
    ["positions that are not an object", { positions: "none" }],
    ["a place that is not an object", { positions: { menu: 12 } }],
    ["a text coordinate", { positions: { menu: { x: "1", y: 2 } } }],
    ["a negative coordinate", { positions: { menu: { x: -1, y: 2 } } }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseWindowPositions(raw)).toBeNull();
  });
});

describe("parseWindowPosition", () => {
  it("reads a whole-number place", () => {
    expect(parseWindowPosition({ x: 12, y: 0 })).toEqual({ x: 12, y: 0 });
  });

  it.each([
    ["a fraction", { x: 1.5, y: 0 }],
    ["a value over the limit", { x: 0, y: 20_001 }],
    ["a missing coordinate", { x: 1 }],
    ["an extra item", { x: 1, y: 2, z: 3 }],
    ["nothing", null],
  ])("does not accept %s", (_name, raw) => {
    expect(parseWindowPosition(raw)).toBeNull();
  });
});

describe("toWindowName", () => {
  it("names the menu and every window that can be opened", () => {
    expect(toWindowName("menu")).toBe("menu");
    expect(toWindowName("trainingData")).toBe("training_data");
    for (const windowId of AVAILABLE_WINDOWS) {
      const name = toWindowName(windowId);
      expect(name).not.toBeNull();
      expect(isWindowName(name ?? "")).toBe(true);
    }
  });

  it("has no name for a window of the next stage", () => {
    expect(toWindowName("gesture")).toBeNull();
    expect(isWindowName("gesture")).toBe(false);
  });
});

describe("toStoredPosition", () => {
  it("rounds and keeps the place inside the limit", () => {
    expect(toStoredPosition({ x: 12.6, y: -4 })).toEqual({ x: 13, y: 0 });
    expect(toStoredPosition({ x: 99_999, y: 7 })).toEqual({ x: 20_000, y: 7 });
  });
});
