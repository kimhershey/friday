/**
 * @file useVoiceStatus.ts
 * @description 상태 스트림을 받아 음성 상태, 화면 모드, 소리 크기 측정값을 최신으로 유지하는 훅입니다.
 * @module features/voice-status/hooks/useVoiceStatus
 */

"use client";

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import {
  openVoiceStatusStream,
  requestScreenMode,
} from "@/features/voice-status/services/voiceStatusClient";
import {
  UNAVAILABLE_STATUS,
  type LevelReading,
  type ScreenMode,
  type VoiceStatus,
} from "@/features/voice-status/types/voiceStatus";

/** 스트림의 첫 값을 받기 전의 화면 모드. 판이 보여야 구성 요소의 상태를 볼 수 있으므로 최대화입니다. */
const INITIAL_SCREEN_MODE: ScreenMode = "maximized";

export type VoicePresence = {
  /** 지금의 음성 상태. 스트림의 첫 값을 기다리는 동안은 null, 스트림이 닿지 않으면 연결 끊김 */
  status: VoiceStatus | null;
  /** 지금의 화면 모드 */
  screenMode: ScreenMode;
  /** 마지막으로 받은 측정값. 초당 30번까지 바뀌므로 화면을 다시 그리지 않게 ref에 둡니다. */
  levels: RefObject<LevelReading | null>;
  /** 화면 모드를 바꿉니다. 바로 이 화면에 반영하고 백엔드에 알립니다. */
  changeScreenMode: (mode: ScreenMode) => void;
};

/**
 * 상태 스트림을 열어 음성 상태와 화면 모드를 돌려줍니다.
 * @returns {VoicePresence} 음성 상태, 화면 모드, 측정값, 화면 모드를 바꾸는 함수
 */
export function useVoiceStatus(): VoicePresence {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [screenMode, setScreenMode] = useState<ScreenMode>(INITIAL_SCREEN_MODE);
  const levels = useRef<LevelReading | null>(null);

  useEffect(() => {
    // 스트림을 열고, 사건마다 화면 상태에 반영합니다.
    return openVoiceStatusStream({
      onVoice: setStatus,
      onScreenMode: setScreenMode,
      onLevel: (sample) => {
        levels.current = { sample, receivedAtMs: performance.now() };
      },
      onDown: () => {
        levels.current = null;
        setStatus(UNAVAILABLE_STATUS);
      },
    });
  }, []);

  const changeScreenMode = useCallback((mode: ScreenMode): void => {
    // 단추를 누르면 바로 바뀌어 보이게 합니다. 백엔드에 닿지 못해도 이 화면은 바뀌고,
    // 스트림이 다시 이어지면 백엔드의 모드를 따릅니다.
    setScreenMode(mode);
    void requestScreenMode(mode);
  }, []);

  return { status, screenMode, levels, changeScreenMode };
}
