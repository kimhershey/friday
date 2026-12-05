/**
 * @file audio.ts
 * @description 첫 설정의 "마이크와 스피커" 단계(UI-18)가 다루는 값의 모양입니다. 백엔드(backend/app/schemas/audio_devices.py)와 같습니다.
 * @module features/first-run/types/audio
 */

/** 소리 장치를 볼 수 있는지: 볼 수 있음, 호스트 에이전트가 없음, 호스트 에이전트가 소리 장치 없이 돎. */
export const AUDIO_AVAILABILITIES = ["ready", "host_offline", "no_audio"] as const;

export type AudioAvailability = (typeof AUDIO_AVAILABILITIES)[number];

/** 고르는 장치의 종류: 마이크, 스피커. */
export type AudioDeviceKind = "input" | "output";

export type AudioDevices = {
  availability: AudioAvailability;
  /** 고를 수 있는 마이크 장치의 이름 */
  inputs: string[];
  /** 고를 수 있는 스피커 장치의 이름 */
  outputs: string[];
  /** 지금 쓰는 마이크 장치. 빈 글이면 운영체제의 기본 장치 */
  input: string;
  /** 지금 쓰는 스피커 장치. 빈 글이면 운영체제의 기본 장치 */
  output: string;
  /** 마이크가 열려 소리가 들어오고 있는지 */
  microphoneOpen: boolean;
  /** 방금 1초쯤 사이에 마이크로 들어온 가장 큰 소리(0~255) */
  microphoneLevel: number;
};

/** 바꿀 장치. 적지 않은 쪽은 그대로 둡니다. */
export type AudioSelection = Partial<Record<AudioDeviceKind, string>>;

/** 마이크 줄에 적는 상태: 확인하는 중, 잘 들림, 소리가 작음, 닫혀 있음, 호스트 에이전트 없음, 소리 장치 없이 돎. */
export type MicrophoneState =
  | "checking"
  | "heard"
  | "quiet"
  | "closed"
  | "host_offline"
  | "no_audio";

/** 호출어를 불러 보는 횟수. */
export const WAKE_TRIAL_TARGET = 3;
