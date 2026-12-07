/**
 * @file voiceOutput.ts
 * @description 설정 창의 음성 탭이 다루는, 프라이데이가 말하는 속도와 음량, 글로 물은 답도 읽을지의 모양입니다. 백엔드(backend/app/schemas/voice_output.py)와 같습니다.
 * @module features/settings/types/voiceOutput
 */

/** 고를 수 있는 말하는 속도(1이 보통). 낮은 것부터 적습니다. */
export const SPEECH_SPEED_LEVELS = [0.7, 0.85, 1, 1.15, 1.3, 1.5] as const;

/** 고를 수 있는 말하는 음량(1이 만든 소리 그대로). 낮은 것부터 적습니다. */
export const SPEECH_VOLUME_LEVELS = [0.4, 0.6, 0.8, 1, 1.2, 1.4] as const;

/** 처음 값. 속도와 음량 모두 1입니다. */
export const NORMAL_SPEECH_LEVEL = 1;

export type VoiceOutput = {
  /** 말하는 속도 */
  speed: number;
  /** 말하는 음량 */
  volume: number;
  /** 화면에 글로 물은 질문의 답도 소리 내어 읽을지(VR-20) */
  readsTypedAnswers: boolean;
};

/** 말하는 방식에서 바꿀 항목. 적은 것만 바뀝니다. */
export type VoiceOutputPatch = Partial<VoiceOutput>;
