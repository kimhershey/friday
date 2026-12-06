/**
 * @file voiceOutput.test.ts
 * @description 프라이데이가 말하는 속도와 음량의 설정을 읽고, 바꾸는 요청의 내용을 거르는 것을 확인합니다.
 * @module features/settings/lib/voiceOutput.test
 */

import { describe, expect, it } from "vitest";

import {
  parseVoiceOutput,
  sanitizeVoiceOutputPatch,
  toVoiceOutputBody,
  toVolumePercent,
} from "@/features/settings/lib/voiceOutput";
import { SPEECH_SPEED_LEVELS, SPEECH_VOLUME_LEVELS } from "@/features/settings/types/voiceOutput";

describe("parseVoiceOutput", () => {
  it("정해 둔 단계의 속도와 음량, 글로 물은 답도 읽을지를 읽는다", () => {
    expect(parseVoiceOutput({ speed: 0.85, volume: 1.2, reads_typed_answers: false })).toEqual({
      speed: 0.85,
      volume: 1.2,
      readsTypedAnswers: false,
    });
    expect(parseVoiceOutput({ speed: 1.0, volume: 1.0, reads_typed_answers: true })).toEqual({
      speed: 1,
      volume: 1,
      readsTypedAnswers: true,
    });
  });

  it("모양이 다르거나 단계 밖이면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      "fast",
      {},
      { speed: 1, reads_typed_answers: false },
      { speed: "1", volume: 1, reads_typed_answers: false },
      { speed: 1.1, volume: 1, reads_typed_answers: false },
      { speed: 1, volume: 2, reads_typed_answers: false },
      { speed: 1, volume: 1 },
      { speed: 1, volume: 1, reads_typed_answers: "yes" },
    ];
    for (const data of cases) {
      expect(parseVoiceOutput(data)).toBeNull();
    }
  });
});

describe("sanitizeVoiceOutputPatch", () => {
  it("적은 항목만 넘긴다", () => {
    expect(sanitizeVoiceOutputPatch({ speed: 1.3 })).toEqual({ speed: 1.3 });
    expect(sanitizeVoiceOutputPatch({ speed: 0.7, volume: 0.4 })).toEqual({
      speed: 0.7,
      volume: 0.4,
    });
    expect(sanitizeVoiceOutputPatch({ reads_typed_answers: true })).toEqual({
      reads_typed_answers: true,
    });
  });

  it("빈 요청, 모르는 항목, 단계 밖의 값은 받지 않는다", () => {
    expect(sanitizeVoiceOutputPatch({})).toBeNull();
    expect(sanitizeVoiceOutputPatch({ speed: 1, loudness: 1 })).toBeNull();
    expect(sanitizeVoiceOutputPatch({ speed: 3 })).toBeNull();
    expect(sanitizeVoiceOutputPatch({ volume: "1" })).toBeNull();
    expect(sanitizeVoiceOutputPatch({ reads_typed_answers: "true" })).toBeNull();
    expect(sanitizeVoiceOutputPatch({ readsTypedAnswers: true })).toBeNull();
  });
});

describe("toVoiceOutputBody", () => {
  it("바꾼 항목만 백엔드가 받는 이름으로 옮긴다", () => {
    expect(toVoiceOutputBody({ speed: 1.3 })).toEqual({ speed: 1.3 });
    expect(toVoiceOutputBody({ volume: 0.6, readsTypedAnswers: true })).toEqual({
      volume: 0.6,
      reads_typed_answers: true,
    });
    expect(toVoiceOutputBody({ readsTypedAnswers: false })).toEqual({ reads_typed_answers: false });
    expect(toVoiceOutputBody({})).toEqual({});
  });
});

describe("단계", () => {
  it("속도와 음량 모두 보통(1)이 들어 있고 낮은 것부터다", () => {
    for (const levels of [SPEECH_SPEED_LEVELS, SPEECH_VOLUME_LEVELS]) {
      expect(levels).toContain(1);
      expect([...levels].sort((a, b) => a - b)).toEqual([...levels]);
    }
  });

  it("음량은 퍼센트로 옮긴다", () => {
    expect(SPEECH_VOLUME_LEVELS.map(toVolumePercent)).toEqual([40, 60, 80, 100, 120, 140]);
  });
});
