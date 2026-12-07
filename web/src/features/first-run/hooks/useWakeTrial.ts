/**
 * @file useWakeTrial.ts
 * @description 첫 설정에서 호출어를 불러 보는 동안, 프라이데이가 알아들은 횟수를 음성 상태의 바뀜으로 세는 훅입니다.
 * @module features/first-run/hooks/useWakeTrial
 */

"use client";

import { useState } from "react";

import { nextWakeCount } from "@/features/first-run/lib/audioView";
import type { VoiceState } from "@/features/voice-status/types/voiceStatus";

/**
 * 호출어를 알아들은 횟수를 돌려줍니다. 첫 설정 화면이 열려 있는 동안만 셉니다.
 * @param {VoiceState | null} state - 지금의 음성 상태. 아직 받지 못했으면 null
 * @returns {number} 알아들은 횟수(0~3)
 */
export function useWakeTrial(state: VoiceState | null): number {
  const [previous, setPrevious] = useState<VoiceState | null>(state);
  const [count, setCount] = useState(0);

  // 상태가 바뀐 그 그리기에서 바로 셉니다(앞의 값을 기억해 두는 React의 권장 방식).
  if (state !== previous) {
    setPrevious(state);
    setCount(nextWakeCount(count, previous, state));
  }
  return count;
}
