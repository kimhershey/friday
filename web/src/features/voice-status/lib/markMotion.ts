/**
 * @file markMotion.ts
 * @description 가운데 마크의 막대 길이를 셉니다 — 상태별 모양, 소리 크기를 막대로 옮기기, 길이 다듬기.
 * @module features/voice-status/lib/markMotion
 *
 * 듣는 중에는 마이크 입력, 말하는 중에는 스피커로 나가는 음성의 측정값이 막대를 움직입니다(UI-09).
 * 측정값이 없거나 낡았으면 시간에 따라 움직이는 모양을 씁니다. 그 밖의 상태는 소리와 무관합니다.
 */

import {
  BAR_COUNT,
  BAR_MAX_LENGTH,
  BAR_MIN_LENGTH,
} from "@/features/voice-status/lib/markGeometry";
import {
  LEVEL_BAND_COUNT,
  LEVEL_MAX,
  type LevelReading,
  type LevelSample,
  type LevelSource,
  type VoiceState,
} from "@/features/voice-status/types/voiceStatus";

/** 측정값이 이 시간(ms)보다 오래 오지 않으면 낡은 것으로 보고 시간에 따라 움직입니다. */
export const LEVEL_STALE_MS = 300;

/** 막대가 길어질 때 따라가는 빠르기(ms). */
const ATTACK_MS = 40;
/** 막대가 줄어들 때 따라가는 빠르기(ms). 상태마다 다릅니다. */
const RELEASE_MS: Partial<Record<VoiceState, number>> = { listening: 220, speaking: 160 };
const DEFAULT_RELEASE_MS = 200;

/** 시안의 두 물결이 한 번 도는 시간(ms). */
const SLOW_WAVE_MS = 3600;
const SECOND_WAVE_MS = 5200;
const LISTEN_WAVE_MS = 1800;
const LISTEN_SECOND_WAVE_MS = 2600;
const BREATH_MS = 1600;
/** 말하는 중에 대역의 자리가 고리를 한 바퀴 도는 시간(ms). */
const BAND_TURN_MS = 8000;

/** 생각하는 중에 솟은 구간이 한 물결에서 차지하는 비율. */
const THINK_BUMP_SHARE = 0.24;
/** 말하는 중에 막대마다 주는 고정 차이(±15%). */
const BAR_VARIATION = 0.15;
/** 작은 소리도 보이도록 측정값에 주는 굽이(1보다 작으면 작은 값을 키웁니다). */
const LEVEL_CURVE = 0.7;
/** 대역의 값과 전체 크기를 섞는 비율. */
const BAND_WEIGHT = 0.75;

/** 상태마다 막대를 움직이는 소리. */
const LEVEL_SOURCE_BY_STATE: Partial<Record<VoiceState, LevelSource>> = {
  listening: "microphone",
  speaking: "speaker",
};

/**
 * 0과 1 사이를 부드럽게 오가는 물결 값입니다.
 * @param {number} turns - 물결이 돈 횟수(소수 부분만 씁니다)
 * @returns {number} 0~1
 */
function wave(turns: number): number {
  return 0.5 - 0.5 * Math.cos(2 * Math.PI * turns);
}

/**
 * 값의 소수 부분을 0 이상 1 미만으로 돌려줍니다.
 * @param {number} value - 값
 * @returns {number} 소수 부분
 */
function fraction(value: number): number {
  return value - Math.floor(value);
}

/**
 * 막대마다 정해진 -1~1의 값입니다. 같은 막대는 늘 같은 값을 받습니다.
 * @param {number} index - 막대 번호
 * @returns {number} -1~1
 */
function fixedVariation(index: number): number {
  return fraction(Math.sin(index * 12.9898) * 43758.5453) * 2 - 1;
}

/**
 * 고리의 한 자리에서 대역의 값을 읽습니다. 이웃 대역 사이는 부드럽게 잇습니다.
 * @param {readonly number[]} bands - 대역의 값(0~255)
 * @param {number} position - 대역 자리(소수, 끝을 넘으면 처음으로 돌아갑니다)
 * @returns {number} 0~1
 */
export function sampleBands(bands: readonly number[], position: number): number {
  const wrapped = fraction(position / LEVEL_BAND_COUNT) * LEVEL_BAND_COUNT;
  const lower = Math.floor(wrapped) % LEVEL_BAND_COUNT;
  const upper = (lower + 1) % LEVEL_BAND_COUNT;
  const blend = wave((wrapped - Math.floor(wrapped)) / 2);
  const value = bands[lower] * (1 - blend) + bands[upper] * blend;
  return value / LEVEL_MAX;
}

/**
 * 측정값이 지금 상태의 막대를 움직여도 되는지 봅니다.
 * @param {VoiceState} state - 음성 상태
 * @param {LevelReading | null} reading - 마지막으로 받은 측정값
 * @param {number} nowMs - 지금(performance.now()의 ms)
 * @returns {LevelSample | null} 쓸 측정값. 상태와 맞지 않거나 낡았으면 null
 */
export function usableSample(
  state: VoiceState,
  reading: LevelReading | null,
  nowMs: number,
): LevelSample | null {
  if (reading === null) {
    return null;
  }
  const isMatchingSource = LEVEL_SOURCE_BY_STATE[state] === reading.sample.source;
  const isFresh = nowMs - reading.receivedAtMs <= LEVEL_STALE_MS;
  return isMatchingSource && isFresh ? reading.sample : null;
}

/**
 * 소리와 무관하게 시간에 따라 움직이는 막대 길이를 셉니다.
 * @param {VoiceState} state - 음성 상태
 * @param {number} timeMs - 흐른 시간(ms)
 * @param {number} index - 막대 번호
 * @returns {number} 막대의 길이
 */
export function restingLength(state: VoiceState, timeMs: number, index: number): number {
  // 물결은 고리를 두 번 감습니다(시안의 막대별 시작 시각과 같습니다).
  const firstPhase = (index % (BAR_COUNT / 2)) / (BAR_COUNT / 2);
  const secondPhase = fraction((index * 3) / BAR_COUNT);

  switch (state) {
    case "idle":
      return BAR_MIN_LENGTH + 4 * wave(timeMs / SLOW_WAVE_MS - firstPhase);
    case "listening":
      return (
        6 +
        14 * wave(timeMs / LISTEN_WAVE_MS - firstPhase) +
        6 * wave(timeMs / LISTEN_SECOND_WAVE_MS - secondPhase)
      );
    case "thinking": {
      // 솟은 구간이 고리를 따라 돕니다.
      const phase = fraction(timeMs / SLOW_WAVE_MS - firstPhase);
      const isRaised = phase < THINK_BUMP_SHARE;
      return BAR_MIN_LENGTH + (isRaised ? 21 * Math.sin((Math.PI * phase) / THINK_BUMP_SHARE) : 0);
    }
    case "speaking":
      return (
        6 +
        20 * wave(timeMs / SLOW_WAVE_MS - firstPhase) +
        8 * wave(timeMs / SECOND_WAVE_MS - secondPhase)
      );
    case "working":
      return 7 + 9 * wave(timeMs / SLOW_WAVE_MS - firstPhase);
    case "approval":
      // 모든 막대가 함께 숨 쉬듯 움직입니다.
      return 11 + 9 * wave(timeMs / BREATH_MS);
    case "muted":
    case "unavailable":
      return BAR_MIN_LENGTH;
  }
}

/**
 * 소리 크기 측정값으로 막대 길이를 셉니다.
 * @param {"listening" | "speaking"} state - 듣는 중 또는 말하는 중
 * @param {LevelSample} sample - 측정값
 * @param {number} timeMs - 흐른 시간(ms)
 * @param {number} index - 막대 번호
 * @returns {number} 막대의 길이
 */
export function levelLength(
  state: "listening" | "speaking",
  sample: LevelSample,
  timeMs: number,
  index: number,
): number {
  const firstPhase = (index % (BAR_COUNT / 2)) / (BAR_COUNT / 2);
  const overall = sample.overall / LEVEL_MAX;
  const span = BAR_MAX_LENGTH - BAR_MIN_LENGTH;

  if (state === "listening") {
    // 16개 대역을 고리 둘레에 펼치고, 조용할 때도 잔물결이 보이게 합니다.
    const band = sampleBands(sample.bands, (index / BAR_COUNT) * LEVEL_BAND_COUNT);
    const level = Math.pow(BAND_WEIGHT * band + (1 - BAND_WEIGHT) * overall, LEVEL_CURVE);
    const ripple = 3 * wave(timeMs / (LISTEN_WAVE_MS / 2) - firstPhase);
    return Math.min(BAR_MAX_LENGTH, BAR_MIN_LENGTH + 1 + ripple + (span - 4) * level);
  }

  // 말하는 중: 대역을 좌우 대칭으로 펼치고, 대역의 자리를 천천히 돌립니다.
  const turned = fraction(index / BAR_COUNT + timeMs / BAND_TURN_MS) * BAR_COUNT;
  const mirrored = turned <= BAR_COUNT / 2 ? turned : BAR_COUNT - turned;
  const position = (mirrored / (BAR_COUNT / 2)) * (LEVEL_BAND_COUNT - 1);
  const lower = Math.min(LEVEL_BAND_COUNT - 2, Math.floor(position));
  const blend = position - lower;
  const band = (sample.bands[lower] * (1 - blend) + sample.bands[lower + 1] * blend) / LEVEL_MAX;
  const level = Math.pow(BAND_WEIGHT * band + (1 - BAND_WEIGHT) * overall, LEVEL_CURVE);
  const varied = level * (1 + BAR_VARIATION * fixedVariation(index));
  const ripple = 4 * wave(timeMs / LISTEN_WAVE_MS - firstPhase);
  return Math.min(BAR_MAX_LENGTH, BAR_MIN_LENGTH + 1 + ripple + (span - 5) * Math.min(1, varied));
}

/** 막대가 움직이지 않는 상태. 목표 길이에 닿으면 더 그릴 것이 없습니다. */
const STILL_STATES: readonly VoiceState[] = ["muted", "unavailable"];

/** 막대가 천천히 움직여 덜 자주 그려도 되는 상태와, 그 상태에서 그림 사이에 두는 시간(ms). 초당 30번쯤입니다. */
const SLOW_STATES: readonly VoiceState[] = ["idle", "working", "approval"];
const SLOW_FRAME_MS = 32;

/** 목표 길이에 닿았다고 보는 차이. 그려지는 자릿수(소수 둘째 자리)보다 작습니다. */
const SETTLED_GAP = 0.004;

/**
 * 막대가 움직이지 않는 상태인지 봅니다(음소거, 연결 끊김).
 * @param {VoiceState} state - 음성 상태
 * @returns {boolean} 움직이지 않는 상태면 true
 */
export function isStillState(state: VoiceState): boolean {
  return STILL_STATES.includes(state);
}

/**
 * 그림 사이에 적어도 두어야 하는 시간을 돌려줍니다. 천천히 움직이는 상태는 덜 자주 그려 부담을 줄입니다.
 * @param {VoiceState} state - 음성 상태
 * @returns {number} 그림 사이의 시간(ms). 화면이 그려질 때마다 그리면 0
 */
export function frameIntervalMs(state: VoiceState): number {
  return SLOW_STATES.includes(state) ? SLOW_FRAME_MS : 0;
}

/**
 * 모든 막대가 목표 길이에 닿았는지 봅니다.
 * @param {Float32Array} current - 지금 길이
 * @param {Float32Array} target - 목표 길이
 * @returns {boolean} 모두 닿았으면 true
 */
export function hasSettled(current: Float32Array, target: Float32Array): boolean {
  for (let index = 0; index < current.length; index += 1) {
    if (Math.abs(target[index] - current[index]) > SETTLED_GAP) {
      return false;
    }
  }
  return true;
}

/**
 * 모든 막대의 목표 길이를 셉니다.
 * @param {VoiceState} state - 음성 상태
 * @param {number} timeMs - 흐른 시간(ms)
 * @param {LevelSample | null} sample - 쓸 측정값. 없으면 시간에 따라 움직입니다.
 * @param {Float32Array} target - 결과를 적을 배열(막대 수만큼)
 */
export function fillTargetLengths(
  state: VoiceState,
  timeMs: number,
  sample: LevelSample | null,
  target: Float32Array,
): void {
  const followsLevel = sample !== null && (state === "listening" || state === "speaking");
  for (let index = 0; index < target.length; index += 1) {
    target[index] = followsLevel
      ? levelLength(state, sample, timeMs, index)
      : restingLength(state, timeMs, index);
  }
}

/**
 * 지금 길이를 목표 길이 쪽으로 옮깁니다. 길어질 때는 빠르게, 줄어들 때는 천천히 따라갑니다.
 * @param {Float32Array} current - 지금 길이. 이 배열을 고칩니다.
 * @param {Float32Array} target - 목표 길이
 * @param {number} deltaMs - 앞선 그림 뒤로 흐른 시간(ms)
 * @param {VoiceState} state - 음성 상태
 */
export function easeLengths(
  current: Float32Array,
  target: Float32Array,
  deltaMs: number,
  state: VoiceState,
): void {
  const releaseMs = RELEASE_MS[state] ?? DEFAULT_RELEASE_MS;
  const attackShare = 1 - Math.exp(-deltaMs / ATTACK_MS);
  const releaseShare = 1 - Math.exp(-deltaMs / releaseMs);
  for (let index = 0; index < current.length; index += 1) {
    const gap = target[index] - current[index];
    current[index] += gap * (gap > 0 ? attackShare : releaseShare);
  }
}
