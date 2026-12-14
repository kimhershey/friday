/**
 * @file voiceStatus.test.ts
 * @description 음성 상태 표시의 계산을 확인합니다 — 받은 값 읽기, 막대의 자리, 상태별 모양, 측정값 옮기기.
 * @module features/voice-status/lib/voiceStatus.test
 */

import { describe, expect, it } from "vitest";

import {
  BAR_COUNT,
  BAR_INNER_RADIUS,
  BAR_MAX_LENGTH,
  BAR_MIN_LENGTH,
  angleAt,
  barEndY,
  formatMarkLetters,
} from "@/features/voice-status/lib/markGeometry";
import {
  easeLengths,
  fillTargetLengths,
  frameIntervalMs,
  hasSettled,
  isStillState,
  LEVEL_STALE_MS,
  restingLength,
  sampleBands,
  usableSample,
} from "@/features/voice-status/lib/markMotion";
import {
  parseLevelSample,
  parseScreenMode,
  parseSecondaryView,
  parseVoiceStatus,
  parseVoiceStatusSnapshot,
  parseVoiceTurn,
} from "@/features/voice-status/lib/voiceStatusParse";
import {
  LEVEL_BAND_COUNT,
  VOICE_STATES,
  type LevelSample,
} from "@/features/voice-status/types/voiceStatus";

const QUIET_BANDS = Array.from({ length: LEVEL_BAND_COUNT }, () => 0);
const LOUD_BANDS = Array.from({ length: LEVEL_BAND_COUNT }, () => 255);

function sampleOf(source: LevelSample["source"], bands: number[], overall: number): LevelSample {
  return { source, overall, bands };
}

function targetsFor(
  state: (typeof VOICE_STATES)[number],
  timeMs: number,
  sample: LevelSample | null,
): number[] {
  const target = new Float32Array(BAR_COUNT);
  fillTargetLengths(state, timeMs, sample, target);
  return Array.from(target);
}

describe("받은 값 읽기", () => {
  it("음성 상태와 후속 대기 시간을 읽는다", () => {
    expect(parseVoiceStatus({ state: "listening", follow_up_seconds: 8 })).toEqual({
      state: "listening",
      followUpSeconds: 8,
      work: null,
      wakePreparing: false,
    });
    expect(parseVoiceStatus({ state: "idle", follow_up_seconds: null })).toEqual({
      state: "idle",
      followUpSeconds: null,
      work: null,
      wakePreparing: false,
    });
  });

  it("호출어 준비 중을 읽고, 알리지 않거나 모양이 다르면 준비된 것으로 본다", () => {
    expect(parseVoiceStatus({ state: "idle", wake_preparing: true })?.wakePreparing).toBe(true);
    expect(parseVoiceStatus({ state: "idle", wake_preparing: false })?.wakePreparing).toBe(false);
    expect(parseVoiceStatus({ state: "idle" })?.wakePreparing).toBe(false);
    expect(parseVoiceStatus({ state: "idle", wake_preparing: "yes" })?.wakePreparing).toBe(false);
  });

  it("수행 중이면 하는 일의 이름과 시작한 시각을 읽고, 모양이 다르면 일을 비운다", () => {
    const work = { title: "기억 찾기", started_at: "2026-12-01T06:30:00Z" };

    expect(parseVoiceStatus({ state: "working", follow_up_seconds: null, work })?.work).toEqual({
      title: "기억 찾기",
      startedAt: "2026-12-01T06:30:00Z",
    });
    expect(
      parseVoiceStatus({ state: "working", work: { ...work, started_at: "어제" } })?.work,
    ).toBeNull();
    expect(parseVoiceStatus({ state: "working", work: { title: 3 } })?.work).toBeNull();
  });

  it("모르는 상태와 모양이 다른 값은 받지 않는다", () => {
    expect(parseVoiceStatus({ state: "dancing" })).toBeNull();
    expect(parseVoiceStatus("idle")).toBeNull();
    expect(parseScreenMode({ mode: "sideways" })).toBeNull();
    expect(parseVoiceStatusSnapshot({ voice: { state: "idle" } })).toBeNull();
  });

  it("보조 모니터에 띄울 것을 읽고, 모르는 값은 버린다", () => {
    expect(parseSecondaryView({ mode: "maximized", secondary_view: "panels" })).toBe("panels");
    expect(parseSecondaryView({ mode: "maximized", secondary_view: "mark_only" })).toBe(
      "mark_only",
    );
    expect(parseSecondaryView({ mode: "maximized", secondary_view: "none" })).toBe("none");
    expect(parseSecondaryView({ mode: "maximized" })).toBeNull();
    expect(parseSecondaryView({ secondary_view: "everything" })).toBeNull();
    expect(parseSecondaryView("panels")).toBeNull();
  });

  it("지금의 상태와 화면 모드를 함께 읽는다", () => {
    const snapshot = parseVoiceStatusSnapshot({
      voice: { state: "muted", follow_up_seconds: null },
      display: { mode: "minimized" },
    });

    expect(snapshot).toEqual({
      voice: { state: "muted", followUpSeconds: null, work: null, wakePreparing: false },
      screenMode: "minimized",
    });
  });

  it("측정값은 대역 16개와 0~255의 정수만 받는다", () => {
    expect(parseLevelSample({ source: "speaker", overall: 12, bands: LOUD_BANDS })).toEqual({
      source: "speaker",
      overall: 12,
      bands: LOUD_BANDS,
    });
    expect(parseLevelSample({ source: "speaker", overall: 12, bands: LOUD_BANDS.slice(1) })).toBeNull();
    expect(parseLevelSample({ source: "speaker", overall: 256, bands: LOUD_BANDS })).toBeNull();
    expect(parseLevelSample({ source: "speaker", overall: 1.5, bands: LOUD_BANDS })).toBeNull();
    expect(parseLevelSample({ source: "desk", overall: 1, bands: LOUD_BANDS })).toBeNull();
  });

  it("말로 시작한 턴의 모습을 읽고, 모르는 단계는 받지 않는다", () => {
    const turn = {
      conversation_id: "c1",
      turn_index: 3,
      phase: "answering",
      user_text: "지금 몇 시야?",
      answer_text: "세 시예요.",
    };

    expect(parseVoiceTurn(turn)).toEqual({
      conversationId: "c1",
      turnIndex: 3,
      phase: "answering",
      userText: "지금 몇 시야?",
      answerText: "세 시예요.",
    });
    expect(parseVoiceTurn({ ...turn, phase: "singing" })).toBeNull();
    expect(parseVoiceTurn({ ...turn, conversation_id: null })).toBeNull();
    expect(parseVoiceTurn({ ...turn, answer_text: undefined })).toBeNull();
  });
});

describe("마크의 자리", () => {
  it("막대 120개는 3도마다 놓인다", () => {
    expect(angleAt(0, BAR_COUNT)).toBe(0);
    expect(angleAt(1, BAR_COUNT)).toBe(3);
    expect(angleAt(119, BAR_COUNT)).toBe(357);
  });

  it("막대의 끝 자리는 가장 긴 길이를 넘지 않는다", () => {
    expect(barEndY(0)).toBe(-BAR_INNER_RADIUS);
    expect(barEndY(10)).toBe(-(BAR_INNER_RADIUS + 10));
    expect(barEndY(999)).toBe(-(BAR_INNER_RADIUS + BAR_MAX_LENGTH));
    expect(barEndY(-5)).toBe(-BAR_INNER_RADIUS);
  });

  it("가운데 글자는 이름의 글자 사이에 점을 찍는다", () => {
    expect(formatMarkLetters("FRIDAY")).toBe("F.R.I.D.A.Y");
    expect(formatMarkLetters(" 금요일 ")).toBe("금.요.일");
  });
});

describe("상태별 모양", () => {
  it("어느 상태에서나 막대는 정해진 길이 안에 있다", () => {
    for (const state of VOICE_STATES) {
      for (const timeMs of [0, 450, 1300, 2750, 9100]) {
        const lengths = targetsFor(state, timeMs, null);
        expect(Math.min(...lengths)).toBeGreaterThanOrEqual(BAR_MIN_LENGTH);
        expect(Math.max(...lengths)).toBeLessThanOrEqual(BAR_MAX_LENGTH);
      }
    }
  });

  it("음소거와 연결 끊김은 멈춰 있다", () => {
    for (const state of ["muted", "unavailable"] as const) {
      expect(targetsFor(state, 0, null)).toEqual(targetsFor(state, 1234, null));
      expect(new Set(targetsFor(state, 0, null))).toEqual(new Set([BAR_MIN_LENGTH]));
    }
  });

  it("승인 대기는 모든 막대가 함께 움직인다", () => {
    const early = targetsFor("approval", 100, null);
    const later = targetsFor("approval", 800, null);

    expect(new Set(early).size).toBe(1);
    expect(later[0]).toBeGreaterThan(early[0]);
  });

  it("생각하는 중에는 솟은 구간이 고리를 따라 돈다", () => {
    const peakAt = (timeMs: number): number => {
      const lengths = targetsFor("thinking", timeMs, null).slice(0, BAR_COUNT / 2);
      return lengths.indexOf(Math.max(...lengths));
    };

    expect(peakAt(900)).not.toBe(peakAt(1800));
    // 솟지 않은 막대가 더 많다.
    const raised = targetsFor("thinking", 900, null).filter((length) => length > BAR_MIN_LENGTH);
    expect(raised.length).toBeLessThan(BAR_COUNT / 2);
  });

  it("대기는 낮게, 말하는 중은 크게 움직인다", () => {
    const idlePeak = Math.max(...targetsFor("idle", 700, null));
    const speakingPeak = Math.max(...targetsFor("speaking", 700, null));

    expect(idlePeak).toBeLessThan(10);
    expect(speakingPeak).toBeGreaterThan(20);
    expect(restingLength("working", 0, 0)).toBeLessThan(17);
  });
});

describe("측정값을 막대로 옮기기", () => {
  it("상태와 맞는 곳에서 잰 새 측정값만 쓴다", () => {
    const microphone = { sample: sampleOf("microphone", LOUD_BANDS, 255), receivedAtMs: 1000 };
    const speaker = { sample: sampleOf("speaker", LOUD_BANDS, 255), receivedAtMs: 1000 };

    expect(usableSample("listening", microphone, 1100)).toBe(microphone.sample);
    expect(usableSample("speaking", speaker, 1100)).toBe(speaker.sample);
    // 듣는 중이 아닐 때는 주변 소리에 반응하지 않는다(UI-09).
    expect(usableSample("idle", microphone, 1100)).toBeNull();
    expect(usableSample("thinking", microphone, 1100)).toBeNull();
    expect(usableSample("speaking", microphone, 1100)).toBeNull();
    expect(usableSample("listening", speaker, 1100)).toBeNull();
    // 0.3초 넘게 새 값이 없으면 쓰지 않는다.
    expect(usableSample("listening", microphone, 1000 + LEVEL_STALE_MS + 1)).toBeNull();
    expect(usableSample("listening", null, 1100)).toBeNull();
  });

  it("소리가 클수록 막대가 길어진다", () => {
    for (const [state, source] of [
      ["listening", "microphone"],
      ["speaking", "speaker"],
    ] as const) {
      const quiet = targetsFor(state, 500, sampleOf(source, QUIET_BANDS, 0));
      const loud = targetsFor(state, 500, sampleOf(source, LOUD_BANDS, 255));

      expect(Math.max(...quiet)).toBeLessThan(12);
      expect(Math.min(...loud)).toBeGreaterThan(25);
      expect(Math.max(...loud)).toBeLessThanOrEqual(BAR_MAX_LENGTH);
    }
  });

  it("대역 사이와 고리의 이음매가 끊기지 않는다", () => {
    const bands = QUIET_BANDS.map((_, index) => (index === 0 ? 255 : 0));

    expect(sampleBands(bands, 0)).toBe(1);
    expect(sampleBands(bands, 0.5)).toBeCloseTo(0.5, 5);
    expect(sampleBands(bands, 1)).toBe(0);
    // 마지막 대역과 첫 대역 사이도 이어진다.
    expect(sampleBands(bands, LEVEL_BAND_COUNT - 0.5)).toBeCloseTo(0.5, 5);
    expect(sampleBands(bands, LEVEL_BAND_COUNT)).toBe(1);
  });

  it("말하는 중의 막대는 좌우가 같은 대역을 따른다", () => {
    const bands = QUIET_BANDS.map((_, index) => index * 17);
    const lengths = targetsFor("speaking", 0, sampleOf("speaker", bands, 128));

    // 맨 위(낮은 대역)보다 맨 아래(높은 대역)가 길다.
    expect(lengths[BAR_COUNT / 2]).toBeGreaterThan(lengths[0]);
    // 좌우의 같은 자리는 막대마다의 고정 차이(±15%)와 잔물결 안에서 같다.
    expect(Math.abs(lengths[20] - lengths[BAR_COUNT - 20])).toBeLessThan(8);
  });
});

describe("길이 다듬기", () => {
  it("길어질 때는 빠르게, 줄어들 때는 천천히 따라간다", () => {
    const rising = new Float32Array([5]);
    const falling = new Float32Array([40]);

    easeLengths(rising, new Float32Array([40]), 40, "listening");
    easeLengths(falling, new Float32Array([5]), 40, "listening");

    const risen = rising[0] - 5;
    const fallen = 40 - falling[0];
    expect(risen).toBeGreaterThan(20);
    expect(fallen).toBeLessThan(10);
    expect(risen).toBeGreaterThan(fallen);
  });

  it("말하는 중은 듣는 중보다 빨리 줄어든다", () => {
    const listening = new Float32Array([40]);
    const speaking = new Float32Array([40]);

    easeLengths(listening, new Float32Array([5]), 100, "listening");
    easeLengths(speaking, new Float32Array([5]), 100, "speaking");

    expect(speaking[0]).toBeLessThan(listening[0]);
  });
});

describe("그리기 줄이기", () => {
  it("음소거와 연결 끊김만 멈춘 상태로 본다", () => {
    expect(isStillState("muted")).toBe(true);
    expect(isStillState("unavailable")).toBe(true);
    expect(isStillState("idle")).toBe(false);
    expect(isStillState("speaking")).toBe(false);
  });

  it("천천히 움직이는 상태는 덜 자주 그리고, 소리를 따르는 상태는 화면이 그려질 때마다 그린다", () => {
    expect(frameIntervalMs("idle")).toBeGreaterThan(0);
    expect(frameIntervalMs("working")).toBeGreaterThan(0);
    expect(frameIntervalMs("approval")).toBeGreaterThan(0);
    expect(frameIntervalMs("listening")).toBe(0);
    expect(frameIntervalMs("speaking")).toBe(0);
    expect(frameIntervalMs("thinking")).toBe(0);
  });

  it("멈춘 상태의 막대는 목표 길이로 다가가다 닿으면 다 닿았다고 알린다", () => {
    const current = new Float32Array([40, 20]);
    const target = new Float32Array(2);
    fillTargetLengths("muted", 0, null, target);

    expect(hasSettled(current, target)).toBe(false);
    // 그림을 넉넉히 거듭하면 줄어드는 막대도 목표에 닿습니다.
    for (let frame = 0; frame < 600; frame += 1) {
      easeLengths(current, target, 16, "muted");
    }
    expect(hasSettled(current, target)).toBe(true);
  });
});
