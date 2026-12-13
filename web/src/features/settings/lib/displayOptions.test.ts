/**
 * @file displayOptions.test.ts
 * @description 표시 창 설정의 읽기와 거르기 — 백엔드가 준 값의 모양과, 바꾸는 요청에서 받는 항목을 확인합니다.
 * @module features/settings/lib/displayOptions.test
 */

import { describe, expect, it } from "vitest";

import {
  parseDisplayOptions,
  sanitizeDisplayOptionsPatch,
  toDisplayOptionsBody,
} from "@/features/settings/lib/displayOptions";

const READY = {
  availability: "ready",
  over_fullscreen: false,
  capture_included: true,
  mark_monitor: "second",
  panels_on_top: true,
};

describe("parseDisplayOptions", () => {
  it("reads the options the host agent is using", () => {
    expect(parseDisplayOptions(READY)).toEqual({
      availability: "ready",
      overFullscreen: false,
      captureIncluded: true,
      markMonitor: "second",
      panelsOnTop: true,
    });
  });

  it("reads empty values when the host agent is away", () => {
    const offline = {
      availability: "host_offline",
      over_fullscreen: null,
      capture_included: null,
      mark_monitor: null,
      panels_on_top: null,
    };

    expect(parseDisplayOptions(offline)).toEqual({
      availability: "host_offline",
      overFullscreen: null,
      captureIncluded: null,
      markMonitor: null,
      panelsOnTop: null,
    });
  });

  it.each([
    ["something that is not an object", "ready"],
    ["an unknown availability", { ...READY, availability: "sleeping" }],
    ["a text flag", { ...READY, over_fullscreen: "yes" }],
    ["a missing flag", { ...READY, capture_included: undefined }],
    ["a text choice for keeping panels on top", { ...READY, panels_on_top: "yes" }],
    ["an unknown monitor", { ...READY, mark_monitor: "third" }],
    ["a missing monitor", { ...READY, mark_monitor: undefined }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseDisplayOptions(raw)).toBeNull();
  });
});

describe("toDisplayOptionsBody", () => {
  it("sends only the changed items in the backend's words", () => {
    expect(toDisplayOptionsBody({ overFullscreen: true })).toEqual({ over_fullscreen: true });
    expect(toDisplayOptionsBody({ captureIncluded: false })).toEqual({ capture_included: false });
    expect(toDisplayOptionsBody({ panelsOnTop: false })).toEqual({ panels_on_top: false });
    expect(toDisplayOptionsBody({ markMonitor: "second" })).toEqual({ mark_monitor: "second" });
  });
});

describe("sanitizeDisplayOptionsPatch", () => {
  it("passes known items with usable values", () => {
    const patch = { over_fullscreen: true, capture_included: false, mark_monitor: "primary" };

    expect(sanitizeDisplayOptionsPatch(patch)).toEqual(patch);
  });

  it.each([
    ["nothing", {}],
    ["an unknown item", { capture_excluded: true }],
    ["a text flag", { over_fullscreen: "true" }],
    ["a number flag", { capture_included: 1 }],
    ["a text choice for keeping panels on top", { panels_on_top: "no" }],
    ["an unknown monitor", { mark_monitor: "third" }],
    ["a monitor number", { mark_monitor: 2 }],
  ])("refuses %s", (_name, body) => {
    expect(sanitizeDisplayOptionsPatch(body)).toBeNull();
  });
});
