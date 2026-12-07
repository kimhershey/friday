/**
 * @file listening.test.ts
 * @description 듣기 설정의 읽기와 거르기 — 백엔드가 준 값의 모양, 바꾸는 요청에서 받는 항목, 고르는 칸의 순서를 확인합니다.
 * @module features/settings/lib/listening.test
 */

import { describe, expect, it } from "vitest";

import {
  followUpOptions,
  parseListeningSettings,
  sanitizeListeningPatch,
  toListeningBody,
} from "@/features/settings/lib/listening";

const READY = {
  availability: "ready",
  wake_sensitivity: "normal",
  follow_up_seconds: 8,
  follow_up_choices: [0, 5, 8, 12],
  lowers_other_sounds: true,
};

describe("parseListeningSettings", () => {
  it("reads the settings the host agent is using", () => {
    expect(parseListeningSettings(READY)).toEqual({
      availability: "ready",
      wakeSensitivity: "normal",
      followUpSeconds: 8,
      followUpChoices: [0, 5, 8, 12],
      lowersOtherSounds: true,
    });
  });

  it("reads a PC that cannot lower other sounds", () => {
    const settings = parseListeningSettings({ ...READY, lowers_other_sounds: null });

    expect(settings?.lowersOtherSounds).toBeNull();
  });

  it("reads empty values when the host agent is away", () => {
    const offline = {
      ...READY,
      availability: "host_offline",
      wake_sensitivity: null,
      follow_up_seconds: null,
      lowers_other_sounds: null,
    };

    expect(parseListeningSettings(offline)).toEqual({
      availability: "host_offline",
      wakeSensitivity: null,
      followUpSeconds: null,
      followUpChoices: [0, 5, 8, 12],
      lowersOtherSounds: null,
    });
  });

  it.each([
    ["an unknown availability", { ...READY, availability: "sleeping" }],
    ["an unknown sensitivity", { ...READY, wake_sensitivity: "extreme" }],
    ["a negative time", { ...READY, follow_up_seconds: -1 }],
    ["choices that are not a list", { ...READY, follow_up_choices: "0,5" }],
    ["a text choice", { ...READY, follow_up_choices: [0, "5"] }],
    ["a text flag", { ...READY, lowers_other_sounds: "yes" }],
    ["a missing flag", { ...READY, lowers_other_sounds: undefined }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseListeningSettings(raw)).toBeNull();
  });
});

describe("toListeningBody", () => {
  it("sends only the changed items in the backend's words", () => {
    expect(toListeningBody({ wakeSensitivity: "high" })).toEqual({ wake_sensitivity: "high" });
    expect(toListeningBody({ followUpSeconds: 0 })).toEqual({ follow_up_seconds: 0 });
    expect(toListeningBody({ lowersOtherSounds: false })).toEqual({ lowers_other_sounds: false });
  });
});

describe("sanitizeListeningPatch", () => {
  it("passes known items with usable values", () => {
    const patch = { wake_sensitivity: "low", follow_up_seconds: 12, lowers_other_sounds: true };

    expect(sanitizeListeningPatch(patch)).toEqual(patch);
  });

  it.each([
    ["nothing", {}],
    ["an unknown item", { threshold: 0.2 }],
    ["an unknown sensitivity", { wake_sensitivity: "extreme" }],
    ["a fractional time", { follow_up_seconds: 7.5 }],
    ["a time over the limit", { follow_up_seconds: 601 }],
    ["a text time", { follow_up_seconds: "8" }],
    ["a text flag", { lowers_other_sounds: "true" }],
  ])("refuses %s", (_name, body) => {
    expect(sanitizeListeningPatch(body)).toBeNull();
  });
});

describe("followUpOptions", () => {
  it("puts the times in order and turning it off last", () => {
    expect(followUpOptions([0, 5, 8, 12], 8)).toEqual([5, 8, 12, 0]);
  });

  it("shows a current value that is not among the choices", () => {
    expect(followUpOptions([0, 5, 8, 12], 10)).toEqual([5, 8, 10, 12, 0]);
  });

  it("works before the current value is known", () => {
    expect(followUpOptions([5, 8], null)).toEqual([5, 8]);
  });
});
