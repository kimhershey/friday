/**
 * @file listening.ts
 * @description 설정 창의 음성 탭이 다루는 듣기 설정(호출어 감도와 말소리 문턱, 호출어 일치, 대답한 뒤 이어서 듣는 시간)의 모양입니다. 백엔드(backend/app/schemas/listening_settings.py)와 같습니다.
 * @module features/settings/types/listening
 */

/** 호출어 감도의 단계. 낮은 것부터 적습니다. */
export const WAKE_SENSITIVITIES = ["low", "normal", "high"] as const;

export type WakeSensitivity = (typeof WAKE_SENSITIVITIES)[number];

/** 받아 적은 글이 호출어와 얼마나 비슷해야 받아들일지. 엄격한 것부터 적습니다. */
export const WAKE_MATCHES = ["strict", "normal", "lenient"] as const;

export type WakeMatch = (typeof WAKE_MATCHES)[number];

/** 말소리 문턱을 고르는 범위(가장 작은 값, 가장 큰 값). */
export type ThresholdRange = { min: number; max: number };

/** 듣기 설정을 볼 수 있는지: 볼 수 있음, 호스트 에이전트가 없음, 호스트 에이전트가 소리 장치 없이 돎. */
export const LISTENING_AVAILABILITIES = ["ready", "host_offline", "unsupported"] as const;

export type ListeningAvailability = (typeof LISTENING_AVAILABILITIES)[number];

/** 호출어를 알아들을 준비가 됐는지: 모델을 내려받거나 읽는 중, 부르면 알아들음, 모델을 읽지 못함. */
export const WAKE_READINESSES = ["preparing", "ready", "failed"] as const;

export type WakeReadiness = (typeof WAKE_READINESSES)[number];

/** 이어서 듣는 시간의 한도(초). */
export const FOLLOW_UP_MAX_SECONDS = 600;

export type ListeningSettings = {
  availability: ListeningAvailability;
  /** 호출어 감도. 볼 수 없거나 문턱을 숫자로 따로 골랐으면 null */
  wakeSensitivity: WakeSensitivity | null;
  /** 말소리로 보는 확률의 문턱(0~1). 낮을수록 작은 소리에도 반응. 볼 수 없으면 null */
  speechThreshold: number | null;
  /** 고를 수 있는 문턱의 범위 */
  speechThresholdRange: ThresholdRange;
  /** 호출어 일치. 볼 수 없으면 null */
  wakeMatch: WakeMatch | null;
  /** 호출어를 알아들을 준비가 됐는지. 볼 수 없으면 null */
  wakeReadiness: WakeReadiness | null;
  /** 대답한 뒤 호출어 없이 이어서 듣는 시간(초). 0이면 이어서 듣지 않음. 볼 수 없으면 null */
  followUpSeconds: number | null;
  /** 고를 수 있는 이어서 듣는 시간(초) */
  followUpChoices: number[];
  /** 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추는지. 볼 수 없거나 이 PC에서 할 수 없으면 null */
  lowersOtherSounds: boolean | null;
  /** 말이 끝났다고 보는 조용함의 길이를 말버릇에 맞춰 옮기는지. 볼 수 없거나 호스트 에이전트가 이 기능을 모르면 null */
  adaptsSpeechEnd: boolean | null;
  /** 지금 말이 끝났다고 보는 조용함의 길이(초). 볼 수 없으면 null */
  speechEndSeconds: number | null;
};

/** 듣기 설정에서 바꿀 항목. 적은 것만 바뀝니다. */
export type ListeningPatch = {
  wakeSensitivity?: WakeSensitivity;
  speechThreshold?: number;
  wakeMatch?: WakeMatch;
  followUpSeconds?: number;
  lowersOtherSounds?: boolean;
  adaptsSpeechEnd?: boolean;
};
