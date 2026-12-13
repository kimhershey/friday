/**
 * @file windowPositions.test.ts
 * @description 떠 있는 창을 옮긴 자리의 읽기와 거르기 — 받은 값의 모양, 창 이름의 짝, 기억할 값으로 맞추기를 확인합니다.
 * @module features/hud/lib/windowPositions.test
 */

import { describe, expect, it } from "vitest";

import {
  isPlacedWindowName,
  isWindowName,
  parseWindowPlace,
  parseWindowPlaces,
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

describe("isPlacedWindowName", () => {
  it("메뉴, 기능 창, 판의 이름을 받는다", () => {
    for (const name of ["menu", "settings", "training_data", "system", "recent", "chat", "dock"]) {
      expect(isPlacedWindowName(name)).toBe(true);
    }
    expect(isPlacedWindowName("notices")).toBe(true);
    expect(isPlacedWindowName("setup")).toBe(true);
  });

  it("함께 쓰는 창의 이름과 모르는 이름은 받지 않는다", () => {
    // float 창은 그 안에 보이는 메뉴나 기능 창의 이름으로 기억합니다.
    expect(isPlacedWindowName("float")).toBe(false);
    expect(isPlacedWindowName("trainingData")).toBe(false);
    expect(isPlacedWindowName("calculator")).toBe(false);
  });
});

describe("parseWindowPlace", () => {
  it("주 모니터의 왼쪽이나 위에 있는 자리(음수)도 읽는다", () => {
    expect(parseWindowPlace({ x: -900, y: 40 })).toEqual({ x: -900, y: 40 });
    expect(parseWindowPlace({ x: 2400, y: -300 })).toEqual({ x: 2400, y: -300 });
  });

  it.each([
    ["정수가 아닌 값", { x: 1.5, y: 0 }],
    ["한도를 넘는 값", { x: -20_001, y: 0 }],
    ["글", { x: "1", y: 0 }],
    ["빠진 값", { x: 1 }],
    ["모르는 항목", { x: 1, y: 2, z: 3 }],
    ["객체가 아닌 것", "here"],
  ])("%s은 읽지 않는다", (_name, raw) => {
    expect(parseWindowPlace(raw)).toBeNull();
  });
});

describe("parseWindowPlaces", () => {
  it("아는 창의 자리만 남긴다", () => {
    const raw = {
      places: {
        chat: { x: -900, y: 40 },
        training_data: { x: 10, y: 20 },
        calculator: { x: 1, y: 2 },
      },
    };

    expect(parseWindowPlaces(raw)).toEqual({
      chat: { x: -900, y: 40 },
      training_data: { x: 10, y: 20 },
    });
  });

  it("모양이 다르면 읽지 않는다", () => {
    expect(parseWindowPlaces({ positions: {} })).toBeNull();
    expect(parseWindowPlaces({ places: { chat: { x: "left", y: 2 } } })).toBeNull();
    expect(parseWindowPlaces(null)).toBeNull();
  });
});
