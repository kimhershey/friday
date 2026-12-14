/**
 * @file voiceStatusParse.ts
 * @description 웹 서버가 준 음성 상태, 화면 모드, 소리 크기 측정값의 모양을 확인해 읽습니다.
 * @module features/voice-status/lib/voiceStatusParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  LEVEL_BAND_COUNT,
  LEVEL_MAX,
  LEVEL_SOURCES,
  SCREEN_MODES,
  VOICE_STATES,
  VOICE_TURN_PHASES,
  type LevelSample,
  type LevelSource,
  type ScreenMode,
  SECONDARY_VIEWS,
  type SecondaryView,
  type VoiceState,
  type VoiceStatus,
  type VoiceStatusSnapshot,
  type VoiceTurn,
  type VoiceTurnPhase,
  type WorkStatus,
} from "@/features/voice-status/types/voiceStatus";

/**
 * 값이 정해진 낱말 가운데 하나인지 확인합니다.
 * @param {readonly T[]} allowed - 받아들이는 낱말
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 목록에 있으면 true
 */
function isOneOf<T extends string>(allowed: readonly T[], value: unknown): value is T {
  return allowed.some((item) => item === value);
}

/**
 * 값이 측정값의 범위(0~255) 안의 정수인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 범위 안의 정수이면 true
 */
function isLevel(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= LEVEL_MAX;
}

/**
 * 음성 상태를 읽습니다.
 * @param {unknown} data - 음성 상태의 JSON
 * @returns {VoiceStatus | null} 읽은 상태. 모양이 다르면 null
 */
export function parseVoiceStatus(data: unknown): VoiceStatus | null {
  if (!isRecord(data)) {
    return null;
  }
  const state: unknown = data.state;
  if (!isOneOf<VoiceState>(VOICE_STATES, state)) {
    return null;
  }
  const seconds: unknown = data.follow_up_seconds;
  const hasFollowUp = typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0;
  // 알리지 않는 옛 백엔드는 준비된 것으로 봅니다.
  const wakePreparing = data.wake_preparing === true;
  return {
    state,
    followUpSeconds: hasFollowUp ? seconds : null,
    work: parseWork(data.work),
    wakePreparing,
  };
}

/**
 * 지금 수행하는 일을 읽습니다.
 * @param {unknown} data - 수행하는 일의 JSON
 * @returns {WorkStatus | null} 읽은 일. 없거나 모양이 다르면 null
 */
function parseWork(data: unknown): WorkStatus | null {
  if (!isRecord(data)) {
    return null;
  }
  const { title, started_at: startedAt } = data;
  const hasShape = typeof title === "string" && typeof startedAt === "string";
  if (!hasShape || Number.isNaN(Date.parse(startedAt))) {
    return null;
  }
  return { title, startedAt };
}

/**
 * 화면 모드를 읽습니다.
 * @param {unknown} data - 화면 표시 상태의 JSON
 * @returns {ScreenMode | null} 읽은 모드. 모양이 다르면 null
 */
export function parseScreenMode(data: unknown): ScreenMode | null {
  if (!isRecord(data)) {
    return null;
  }
  const mode: unknown = data.mode;
  return isOneOf<ScreenMode>(SCREEN_MODES, mode) ? mode : null;
}

/**
 * 보조 모니터에 띄울 것을 읽습니다.
 * @param {unknown} data - 화면 표시 상태의 JSON
 * @returns {SecondaryView | null} 읽은 값. 모양이 다르면 null
 */
export function parseSecondaryView(data: unknown): SecondaryView | null {
  if (!isRecord(data)) {
    return null;
  }
  const view: unknown = data.secondary_view;
  return isOneOf<SecondaryView>(SECONDARY_VIEWS, view) ? view : null;
}

/**
 * 소리 크기 측정값 하나를 읽습니다.
 * @param {unknown} data - 측정값의 JSON
 * @returns {LevelSample | null} 읽은 측정값. 모양이 다르면 null
 */
export function parseLevelSample(data: unknown): LevelSample | null {
  if (!isRecord(data)) {
    return null;
  }
  const source: unknown = data.source;
  const overall: unknown = data.overall;
  const bands: unknown = data.bands;
  if (!isOneOf<LevelSource>(LEVEL_SOURCES, source) || !isLevel(overall)) {
    return null;
  }
  const hasAllBands =
    Array.isArray(bands) && bands.length === LEVEL_BAND_COUNT && bands.every(isLevel);
  if (!hasAllBands) {
    return null;
  }
  return { source, overall, bands: bands as number[] };
}

/**
 * 지금의 음성 상태와 화면 모드를 함께 읽습니다.
 * @param {unknown} data - 현재 상태 조회의 JSON
 * @returns {VoiceStatusSnapshot | null} 읽은 값. 모양이 다르면 null
 */
export function parseVoiceStatusSnapshot(data: unknown): VoiceStatusSnapshot | null {
  if (!isRecord(data)) {
    return null;
  }
  const voice = parseVoiceStatus(data.voice);
  const screenMode = parseScreenMode(data.display);
  if (voice === null || screenMode === null) {
    return null;
  }
  return { voice, screenMode };
}

/**
 * 말로 시작한 턴의 지금 모습을 읽습니다.
 * @param {unknown} data - 음성 턴의 JSON
 * @returns {VoiceTurn | null} 읽은 턴. 모양이 다르면 null
 */
export function parseVoiceTurn(data: unknown): VoiceTurn | null {
  if (!isRecord(data)) {
    return null;
  }
  const {
    conversation_id: conversationId,
    turn_index: turnIndex,
    user_text: userText,
    answer_text: answerText,
  } = data;
  const phase: unknown = data.phase;
  const hasTexts = typeof userText === "string" && typeof answerText === "string";
  const hasPlace = typeof conversationId === "string" && typeof turnIndex === "number";
  if (!hasTexts || !hasPlace || !isOneOf<VoiceTurnPhase>(VOICE_TURN_PHASES, phase)) {
    return null;
  }
  return { conversationId, turnIndex, phase, userText, answerText };
}
