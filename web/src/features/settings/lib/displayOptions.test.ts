/**
 * @file displayOptions.test.ts
 * @description 표시 창 설정의 읽기와 거르기 — 백엔드가 준 값의 모양과, 바꾸는 요청에서 받는 항목을 확인합니다.
 * @module features/settings/lib/displayOptions.test
 */

import { describe, expect, it } from "vitest";

import {
  listMarkMonitors,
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
      monitors: [],
    });
  });

  it("reads the sizes of the monitors that are plugged in", () => {
    const monitors = [
      { width: 3840, height: 2160 },
      { width: 1920, height: 1080 },
    ];

    expect(parseDisplayOptions({ ...READY, monitors })?.monitors).toEqual(monitors);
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
      monitors: [],
    });
  });

  it.each([
    ["something that is not an object", "ready"],
    ["an unknown availability", { ...READY, availability: "sleeping" }],
    ["a text flag", { ...READY, over_fullscreen: "yes" }],
    ["a missing flag", { ...READY, capture_included: undefined }],
    ["a text choice for keeping panels on top", { ...READY, panels_on_top: "yes" }],
    ["an unknown monitor", { ...READY, mark_monitor: "fifth" }],
    ["a missing monitor", { ...READY, mark_monitor: undefined }],
    ["monitors that are not a list", { ...READY, monitors: "two" }],
    ["a monitor without a size", { ...READY, monitors: [{ width: 1920 }] }],
    ["a monitor with an empty size", { ...READY, monitors: [{ width: 0, height: 1080 }] }],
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
    ["an unknown monitor", { mark_monitor: "fifth" }],
    ["a monitor number", { mark_monitor: 2 }],
  ])("refuses %s", (_name, body) => {
    expect(sanitizeDisplayOptionsPatch(body)).toBeNull();
  });
});

describe("listMarkMonitors", () => {
  const sizes = [
    { width: 3840, height: 2160 },
    { width: 2560, height: 1600 },
    { width: 1920, height: 1080 },
  ];

  it("lists every plugged-in monitor with its size", () => {
    expect(listMarkMonitors(sizes, "primary")).toEqual([
      { monitor: "primary", size: sizes[0] },
      { monitor: "second", size: sizes[1] },
      { monitor: "third", size: sizes[2] },
    ]);
  });

  it("keeps the chosen monitor in the list when it is not plugged in", () => {
    expect(listMarkMonitors(sizes.slice(0, 1), "third")).toEqual([
      { monitor: "primary", size: sizes[0] },
      { monitor: "third", size: null },
    ]);
  });

  it("offers the first two monitors when the sizes are not known", () => {
    expect(listMarkMonitors([], "primary")).toEqual([
      { monitor: "primary", size: null },
      { monitor: "second", size: null },
    ]);
  });

  it("does not list more monitors than can be chosen", () => {
    const five = [...sizes, sizes[2], sizes[2]];

    expect(listMarkMonitors(five, "primary").map((item) => item.monitor)).toEqual([
      "primary",
      "second",
      "third",
      "fourth",
    ]);
  });
});
