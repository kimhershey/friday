/**
 * @file frameResize.test.ts
 * @description 따로 띄운 창의 크기 바꾸기 계산 — 끈 거리만큼 바꾸기, 한도 안으로 맞추기, 화살표 키의 걸음을 확인합니다.
 * @module common/lib/frameResize.test
 */

import { describe, expect, it } from "vitest";

import {
  RESIZE_KEY_STEP,
  clampFrameSize,
  resizeByDrag,
  resizeStepOf,
} from "@/common/lib/frameResize";

const MIN = { width: 200, height: 120 };
const MAX = { width: 1200, height: 900 };

describe("resizeByDrag", () => {
  it("grows and shrinks by the distance the corner moved", () => {
    const start = { width: 400, height: 300 };

    expect(resizeByDrag(start, { dx: 50, dy: -40 }, MIN, MAX)).toEqual({ width: 450, height: 260 });
  });

  it("stops at the smallest and the largest size", () => {
    const start = { width: 400, height: 300 };

    expect(resizeByDrag(start, { dx: -900, dy: -900 }, MIN, MAX)).toEqual(MIN);
    expect(resizeByDrag(start, { dx: 5000, dy: 5000 }, MIN, MAX)).toEqual(MAX);
  });

  it("rounds a fractional distance to whole pixels", () => {
    const start = { width: 400, height: 300 };

    expect(resizeByDrag(start, { dx: 0.6, dy: -0.4 }, MIN, MAX)).toEqual({ width: 401, height: 300 });
  });
});

describe("clampFrameSize", () => {
  it("keeps the smallest size when the room is smaller than it", () => {
    const room = { width: 150, height: 100 };

    expect(clampFrameSize({ width: 400, height: 300 }, MIN, room)).toEqual(MIN);
  });
});

describe("resizeStepOf", () => {
  it("grows with right and down, shrinks with left and up", () => {
    expect(resizeStepOf("ArrowRight")).toEqual({ dx: RESIZE_KEY_STEP, dy: 0 });
    expect(resizeStepOf("ArrowLeft")).toEqual({ dx: -RESIZE_KEY_STEP, dy: 0 });
    expect(resizeStepOf("ArrowDown")).toEqual({ dx: 0, dy: RESIZE_KEY_STEP });
    expect(resizeStepOf("ArrowUp")).toEqual({ dx: 0, dy: -RESIZE_KEY_STEP });
  });

  it("ignores the other keys", () => {
    expect(resizeStepOf("Enter")).toBeNull();
    expect(resizeStepOf("a")).toBeNull();
  });
});
