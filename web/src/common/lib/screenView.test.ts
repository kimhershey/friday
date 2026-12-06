/**
 * @file screenView.test.ts
 * @description 주소에 적힌 화면의 보기를 정확히 적힌 때만 받는지 확인합니다.
 * @module common/lib/screenView.test
 */

import { describe, expect, it } from "vitest";

import { VEIL_VIEW, WINDOW_VIEW, hasView } from "@/common/lib/screenView";

describe("hasView", () => {
  it("정확히 적힌 보기만 받습니다", () => {
    expect(hasView("window", WINDOW_VIEW)).toBe(true);
    expect(hasView("veil", VEIL_VIEW)).toBe(true);
    expect(hasView("veil", WINDOW_VIEW)).toBe(false);
    expect(hasView("Window", WINDOW_VIEW)).toBe(false);
  });

  it("적지 않았거나 여러 번 적었으면 받지 않습니다", () => {
    expect(hasView(undefined, WINDOW_VIEW)).toBe(false);
    expect(hasView(["window", "window"], WINDOW_VIEW)).toBe(false);
    expect(hasView("", WINDOW_VIEW)).toBe(false);
  });
});
