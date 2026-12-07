/**
 * @file voiceStatusServer.ts
 * @description 웹 서버 쪽에서 백엔드의 음성 상태, 화면 모드, 음성 대화 정지 API(IF-02)를 부릅니다.
 * @module features/voice-status/services/voiceStatusServer
 */

import "server-only";

import { openBackendEventStream, requestBackendJson } from "@/common/server/backendClient";
import type { BackendResult, BackendStreamResult } from "@/common/types/backend";
import type { ScreenMode, SecondaryView } from "@/features/voice-status/types/voiceStatus";

const VOICE_STATUS_PATH = "/voice-status";
const VOICE_STATUS_STREAM_PATH = `${VOICE_STATUS_PATH}/stream`;
const SCREEN_MODE_PATH = "/display/mode";
const SECONDARY_VIEW_PATH = "/display/secondary-view";
const VOICE_STOP_PATH = "/voice-session/stop";

/**
 * 지금의 음성 상태와 화면 모드를 묻습니다.
 * @returns {Promise<BackendResult>} 음성 상태와 화면 표시 상태
 */
export function fetchVoiceStatus(): Promise<BackendResult> {
  return requestBackendJson("GET", VOICE_STATUS_PATH);
}

/**
 * 음성 상태, 화면 모드, 소리 크기 측정값의 스트림을 엽니다.
 * @param {AbortSignal} signal - 브라우저가 연결을 끊었을 때 켜지는 신호
 * @returns {Promise<BackendStreamResult>} 스트림, 거절, 닿지 못함 가운데 하나
 */
export function openVoiceStatusStream(signal: AbortSignal): Promise<BackendStreamResult> {
  return openBackendEventStream(VOICE_STATUS_STREAM_PATH, signal);
}

/**
 * 화면 모드를 바꿉니다.
 * @param {ScreenMode} mode - 확인된 화면 모드
 * @returns {Promise<BackendResult>} 바꾼 뒤의 화면 표시 상태
 */
export function saveScreenMode(mode: ScreenMode): Promise<BackendResult> {
  return requestBackendJson("PUT", SCREEN_MODE_PATH, { body: { mode } });
}

/**
 * 보조 모니터에 띄울 것을 바꿉니다(UI-11).
 * @param {SecondaryView} view - 확인된 값
 * @returns {Promise<BackendResult>} 바꾼 뒤의 화면 표시 상태
 */
export function saveSecondaryView(view: SecondaryView): Promise<BackendResult> {
  return requestBackendJson("PUT", SECONDARY_VIEW_PATH, { body: { view } });
}

/**
 * 프라이데이의 말하기와 답 만들기를 멈춥니다.
 * @returns {Promise<BackendResult>} 내용 없는 성공 또는 오류
 */
export function stopVoiceTurn(): Promise<BackendResult> {
  return requestBackendJson("POST", VOICE_STOP_PATH);
}
