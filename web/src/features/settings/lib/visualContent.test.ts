/**
 * @file visualContent.test.ts
 * @description "눈으로 봐야 할 내용이 생기면" 할 일의 읽기 — 백엔드가 준 값의 모양을 확인합니다.
 * @module features/settings/lib/visualContent.test
 */

import { describe, expect, it } from "vitest";

import { isVisualContentAction, parseVisualContent } from "@/features/settings/lib/visualContent";

describe("parseVisualContent", () => {
  it("reads the chosen action", () => {
    expect(parseVisualContent({ action: "maximize" })).toBe("maximize");
    expect(parseVisualContent({ action: "announce" })).toBe("announce");
  });

  it.each([
    ["something that is not an object", "maximize"],
    ["nothing", null],
    ["an unknown action", { action: "shout" }],
    ["a missing action", {}],
    ["a flag", { action: true }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseVisualContent(raw)).toBeNull();
  });
});

describe("isVisualContentAction", () => {
  it("knows only the two actions", () => {
    expect(isVisualContentAction("announce")).toBe(true);
    expect(isVisualContentAction("minimize")).toBe(false);
    expect(isVisualContentAction(1)).toBe(false);
  });
});
