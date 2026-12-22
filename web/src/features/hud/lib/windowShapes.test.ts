/**
 * @file windowShapes.test.ts
 * @description 따로 띄운 창의 모양(접었는지, 바꾼 크기)의 읽기와 거르기, 보낼 모양으로 바꾸기를 확인합니다.
 * @module features/hud/lib/windowShapes.test
 */

import { describe, expect, it } from "vitest";

import {
  DEFAULT_WINDOW_SHAPE,
  WINDOW_SIZE_MAX,
  WINDOW_SIZE_MIN,
  isShapedWindowName,
  parseWindowShape,
  parseWindowShapes,
  toShapeBody,
  withShape,
} from "@/features/hud/lib/windowShapes";

describe("isShapedWindowName", () => {
  it("accepts the titled panels and the floating windows", () => {
    expect(isShapedWindowName("system")).toBe(true);
    expect(isShapedWindowName("recent")).toBe(true);
    expect(isShapedWindowName("chat")).toBe(true);
    expect(isShapedWindowName("settings")).toBe(true);
    expect(isShapedWindowName("side_jobs")).toBe(true);
    expect(isShapedWindowName("side_activity")).toBe(true);
  });

  it("rejects the windows without a shape", () => {
    expect(isShapedWindowName("dock")).toBe(false);
    expect(isShapedWindowName("notices")).toBe(false);
    expect(isShapedWindowName("nowhere")).toBe(false);
  });
});

describe("parseWindowShape", () => {
  it("reads the fold and the size", () => {
    expect(parseWindowShape({ is_folded: true, width: 400, height: 300 })).toEqual({
      isFolded: true,
      isExpanded: false,
      size: { width: 400, height: 300 },
    });
  });

  it("reads whether the window is expanded", () => {
    expect(parseWindowShape({ is_expanded: true })).toEqual({
      isFolded: false,
      isExpanded: true,
      size: null,
    });
    expect(parseWindowShape({ is_expanded: "yes" })).toBeNull();
  });

  it("fills the items left out with the first shape", () => {
    expect(parseWindowShape({})).toEqual(DEFAULT_WINDOW_SHAPE);
    expect(parseWindowShape({ is_folded: false, width: null, height: null })).toEqual(
      DEFAULT_WINDOW_SHAPE,
    );
  });

  it("takes the size only when both lengths are there", () => {
    expect(parseWindowShape({ width: 400 })).toEqual(DEFAULT_WINDOW_SHAPE);
  });

  it("rejects lengths out of range, other types and unknown items", () => {
    expect(parseWindowShape({ width: WINDOW_SIZE_MIN - 1, height: 300 })).toBeNull();
    expect(parseWindowShape({ width: 400, height: WINDOW_SIZE_MAX + 1 })).toBeNull();
    expect(parseWindowShape({ width: 400.5, height: 300 })).toBeNull();
    expect(parseWindowShape({ is_folded: "yes" })).toBeNull();
    expect(parseWindowShape({ is_folded: true, depth: 3 })).toBeNull();
    expect(parseWindowShape([])).toBeNull();
    expect(parseWindowShape(null)).toBeNull();
  });
});

describe("parseWindowShapes", () => {
  it("reads the shapes by the window names and skips unknown windows", () => {
    const raw = {
      shapes: {
        chat: { is_folded: false, width: 500, height: 400 },
        system: { is_folded: true, width: null, height: null },
        nowhere: { is_folded: true, width: null, height: null },
      },
    };

    expect(parseWindowShapes(raw)).toEqual({
      chat: { isFolded: false, isExpanded: false, size: { width: 500, height: 400 } },
      system: { isFolded: true, isExpanded: false, size: null },
    });
  });

  it("rejects a body of another shape", () => {
    expect(parseWindowShapes(null)).toBeNull();
    expect(parseWindowShapes({})).toBeNull();
    expect(parseWindowShapes({ shapes: { chat: { width: "wide" } } })).toBeNull();
  });
});

describe("toShapeBody", () => {
  it("writes the shape in the backend's item names", () => {
    const shape = { isFolded: true, isExpanded: true, size: { width: 400, height: 300 } };
    expect(toShapeBody(shape)).toEqual({
      is_folded: true,
      is_expanded: true,
      width: 400,
      height: 300,
    });
    expect(toShapeBody(DEFAULT_WINDOW_SHAPE)).toEqual({
      is_folded: false,
      is_expanded: false,
      width: null,
      height: null,
    });
  });
});

describe("withShape", () => {
  const folded = { isFolded: true, isExpanded: false, size: null };

  it("adds or replaces the shape of one window", () => {
    const sized = { isFolded: false, isExpanded: false, size: { width: 400, height: 300 } };

    expect(withShape({ chat: folded }, "system", sized)).toEqual({ chat: folded, system: sized });
    expect(withShape({ chat: folded }, "chat", sized)).toEqual({ chat: sized });
  });

  it("keeps a window that is only expanded", () => {
    const expanded = { isFolded: false, isExpanded: true, size: null };

    expect(withShape({}, "chat", expanded)).toEqual({ chat: expanded });
  });

  it("drops a window that went back to the first shape", () => {
    expect(withShape({ chat: folded, system: folded }, "chat", DEFAULT_WINDOW_SHAPE)).toEqual({
      system: folded,
    });
  });
});
