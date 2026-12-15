/**
 * @file audioView.ts
 * @description 소리 장치의 상태를 화면에 적을 값으로 바꿉니다: 마이크의 상태 고르기, 장치의 이름 적기, 호출어를 알아들은 횟수 세기.
 * @module features/first-run/lib/audioView
 */

import type { RowTone } from "@/features/first-run/lib/setupView";
import {
  WAKE_TRIAL_TARGET,
  type AudioDevices,
  type MicrophoneState,
} from "@/features/first-run/types/audio";
import type { VoiceState } from "@/features/voice-status/types/voiceStatus";

/** 마이크로 들어온 가장 큰 소리가 이 값(0~255) 이상이면 잘 들린다고 봅니다. 최대의 절반쯤(-30dB)입니다. */
export const HEARD_LEVEL = 128;

/** 장치의 이름과 소리 방식 사이를 가르는 글. 호스트 에이전트가 "장치 이름, 소리 방식" 꼴로 알립니다. */
const HOST_API_SEPARATOR = ", ";

const MICROPHONE_TONES: Readonly<Record<MicrophoneState, RowTone>> = {
  checking: "muted",
  heard: "ok",
  quiet: "muted",
  closed: "warn",
  host_offline: "warn",
  no_audio: "warn",
};

/**
 * 방금 들어온 소리가 잘 들리는 크기인지 봅니다.
 * @param {AudioDevices} devices - 소리 장치의 상태
 * @returns {boolean} 마이크가 열려 있고 소리가 충분히 크면 true
 */
export function isHeard(devices: AudioDevices): boolean {
  return devices.microphoneOpen && devices.microphoneLevel >= HEARD_LEVEL;
}

/**
 * 마이크 줄에 적을 상태를 고릅니다.
 * @param {AudioDevices | null} devices - 소리 장치의 상태. 아직 읽지 못했으면 null
 * @param {boolean} hasHeard - 이 마이크로 충분히 큰 소리가 한 번이라도 들어왔는지
 * @returns {MicrophoneState} 마이크의 상태
 */
export function microphoneState(
  devices: AudioDevices | null,
  hasHeard: boolean,
): MicrophoneState {
  if (devices === null) {
    return "checking";
  }
  if (devices.availability !== "ready") {
    return devices.availability;
  }
  if (!devices.microphoneOpen) {
    return "closed";
  }
  if (hasHeard || isHeard(devices)) {
    return "heard";
  }
  return "quiet";
}

/**
 * 마이크의 상태에 입힐 색을 고릅니다.
 * @param {MicrophoneState} state - 마이크의 상태
 * @returns {RowTone} 값의 색
 */
export function microphoneTone(state: MicrophoneState): RowTone {
  return MICROPHONE_TONES[state];
}

/**
 * 장치의 이름에서 끝에 붙은 소리 방식을 떼어 사람이 읽을 이름으로 만듭니다.
 * @param {string} name - "마이크 (USB), MME" 같은 이름
 * @returns {string} "마이크 (USB)" 같은 이름. 소리 방식이 붙지 않았으면 그대로
 */
export function deviceLabel(name: string): string {
  const cut = name.lastIndexOf(HOST_API_SEPARATOR);
  if (cut <= 0) {
    return name;
  }
  return name.slice(0, cut);
}

/**
 * 고르는 칸에 넣을 장치의 이름을 만듭니다. 지금 쓰는 장치가 목록에 없으면(설정 파일에 적은 이름) 앞에 넣습니다.
 * @param {string[]} names - 고를 수 있는 장치의 이름
 * @param {string} current - 지금 쓰는 장치. 빈 글이면 기본 장치
 * @returns {string[]} 칸에 넣을 이름(기본 장치는 빼고)
 */
export function deviceOptions(names: string[], current: string): string[] {
  if (current === "" || names.includes(current)) {
    return names;
  }
  return [current, ...names];
}

/** 이 상태에서 듣기로 바뀌면 호출어를 알아들은 것입니다. 생각 중은 이름만 부른 말을 확인한 뒤입니다. */
const WAKE_ORIGINS: ReadonlySet<VoiceState> = new Set<VoiceState>([
  "idle",
  "thinking",
]);

/**
 * 음성 상태가 바뀔 때 호출어를 알아들은 횟수를 셉니다. 기다리다가 듣기로 바뀌면 알아들은 것입니다.
 * 듣는 중에 이름만 다시 부르면 생각 중을 거쳐 듣기로 돌아오므로 그것도 셉니다.
 * 답을 말한 뒤의 후속 대기(말하는 중 → 듣기)는 세지 않습니다.
 * @param {number} count - 지금까지 센 횟수
 * @param {VoiceState | null} previous - 앞의 음성 상태
 * @param {VoiceState | null} next - 바뀐 음성 상태
 * @returns {number} 센 횟수. 불러 보는 횟수를 넘지 않습니다.
 */
export function nextWakeCount(
  count: number,
  previous: VoiceState | null,
  next: VoiceState | null,
): number {
  // 1) 듣기로 바뀐 것이 아니면 세지 않습니다.
  if (next !== "listening" || previous === null) {
    return count;
  }
  // 2) 기다림이나 이름만 부른 말을 확인한 뒤에서 온 듣기만 셉니다.
  const isWake = WAKE_ORIGINS.has(previous);
  if (!isWake) {
    return count;
  }
  return Math.min(WAKE_TRIAL_TARGET, count + 1);
}
