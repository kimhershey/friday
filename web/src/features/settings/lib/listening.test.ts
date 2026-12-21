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
  stepToThreshold,
  thresholdToStep,
  toListeningBody,
  wakeReadinessToShow,
} from "@/features/settings/lib/listening";

const READY = {
  availability: "ready",
  wake_sensitivity: "normal",
  follow_up_seconds: 8,
  follow_up_choices: [0, 5, 8, 12],
  lowers_other_sounds: true,
  speech_threshold: 0.5,
  speech_threshold_range: [0.2, 0.8],
  wake_match: "strict",
  wake_readiness: "ready",
  adapts_speech_end: false,
  speech_end_seconds: 0.8,
};

describe("parseListeningSettings", () => {
  it("reads the settings the host agent is using", () => {
    expect(parseListeningSettings(READY)).toEqual({
      availability: "ready",
      wakeSensitivity: "normal",
      speechThreshold: 0.5,
      speechThresholdRange: { min: 0.2, max: 0.8 },
      wakeMatch: "strict",
      wakeReadiness: "ready",
      followUpSeconds: 8,
      followUpChoices: [0, 5, 8, 12],
      lowersOtherSounds: true,
      adaptsSpeechEnd: false,
      speechEndSeconds: 0.8,
    });
  });

  it("reads an answer written before the end of speech could be fitted", () => {
    const settings = parseListeningSettings({
      ...READY,
      adapts_speech_end: undefined,
      speech_end_seconds: undefined,
    });

    expect(settings?.adaptsSpeechEnd).toBeNull();
    expect(settings?.speechEndSeconds).toBeNull();
  });

  it("reads a threshold chosen as a number, apart from the three levels", () => {
    const settings = parseListeningSettings({
      ...READY,
      wake_sensitivity: null,
      speech_threshold: 0.42,
      wake_match: "lenient",
    });

    expect(settings?.wakeSensitivity).toBeNull();
    expect(settings?.speechThreshold).toBe(0.42);
    expect(settings?.wakeMatch).toBe("lenient");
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
      speech_threshold: null,
      wake_match: null,
      wake_readiness: null,
      adapts_speech_end: null,
      speech_end_seconds: null,
    };

    expect(parseListeningSettings(offline)).toEqual({
      availability: "host_offline",
      wakeSensitivity: null,
      speechThreshold: null,
      speechThresholdRange: { min: 0.2, max: 0.8 },
      wakeMatch: null,
      wakeReadiness: null,
      followUpSeconds: null,
      followUpChoices: [0, 5, 8, 12],
      lowersOtherSounds: null,
      adaptsSpeechEnd: null,
      speechEndSeconds: null,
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
    ["a text choice about the end of speech", { ...READY, adapts_speech_end: "yes" }],
    ["a length of quiet that is not positive", { ...READY, speech_end_seconds: 0 }],
    ["a threshold above one", { ...READY, speech_threshold: 1.5 }],
    ["an unknown readiness", { ...READY, wake_readiness: "sleeping" }],
    ["an unknown match", { ...READY, wake_match: "loose" }],
    ["a broken range", { ...READY, speech_threshold_range: [0.8, 0.2] }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseListeningSettings(raw)).toBeNull();
  });
});

describe("wakeReadinessToShow", () => {
  it("tells that the wake model is still being prepared", () => {
    const settings = parseListeningSettings({ ...READY, wake_readiness: "preparing" });

    expect(settings?.wakeReadiness).toBe("preparing");
    expect(wakeReadinessToShow(settings)).toBe("preparing");
  });

  it("tells that the wake model could not be loaded", () => {
    const settings = parseListeningSettings({ ...READY, wake_readiness: "failed" });

    expect(wakeReadinessToShow(settings)).toBe("failed");
  });

  it("has nothing to tell once a call can be heard", () => {
    expect(wakeReadinessToShow(parseListeningSettings(READY))).toBeNull();
  });

  it("has nothing to tell before the settings arrive or when the host agent is away", () => {
    const offline = parseListeningSettings({
      ...READY,
      availability: "host_offline",
      wake_sensitivity: null,
      follow_up_seconds: null,
      lowers_other_sounds: null,
      speech_threshold: null,
      wake_match: null,
      wake_readiness: null,
    });

    expect(offline).not.toBeNull();
    expect(wakeReadinessToShow(offline)).toBeNull();
    expect(wakeReadinessToShow(null)).toBeNull();
  });
});

describe("toListeningBody", () => {
  it("sends only the changed items in the backend's words", () => {
    expect(toListeningBody({ wakeSensitivity: "high" })).toEqual({ wake_sensitivity: "high" });
    expect(toListeningBody({ followUpSeconds: 0 })).toEqual({ follow_up_seconds: 0 });
    expect(toListeningBody({ lowersOtherSounds: false })).toEqual({ lowers_other_sounds: false });
    expect(toListeningBody({ adaptsSpeechEnd: true })).toEqual({ adapts_speech_end: true });
    expect(toListeningBody({ speechThreshold: 0.42, wakeMatch: "normal" })).toEqual({
      speech_threshold: 0.42,
      wake_match: "normal",
    });
  });
});

describe("sanitizeListeningPatch", () => {
  it("passes known items with usable values", () => {
    const patch = {
      wake_sensitivity: "low",
      speech_threshold: 0.42,
      wake_match: "lenient",
      follow_up_seconds: 12,
      lowers_other_sounds: true,
      adapts_speech_end: true,
    };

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
    ["a text choice about the end of speech", { adapts_speech_end: "true" }],
    ["a threshold below the range", { speech_threshold: 0.1 }],
    ["a threshold above the range", { speech_threshold: 0.85 }],
    ["a text threshold", { speech_threshold: "0.5" }],
    ["an unknown match", { wake_match: "loose" }],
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

describe("말소리 문턱과 미는 칸의 눈금", () => {
  it("0.01 단위로 오가고, 떠도는 소수 오차를 남기지 않는다", () => {
    expect(thresholdToStep(0.35)).toBe(35);
    expect(stepToThreshold(35)).toBe(0.35);
    expect(stepToThreshold(thresholdToStep(0.2))).toBe(0.2);
    expect(stepToThreshold(34.6)).toBe(0.35);
  });
});
