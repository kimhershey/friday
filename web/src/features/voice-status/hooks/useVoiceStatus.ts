/**
 * @file useVoiceStatus.ts
 * @description 상태 스트림을 받아 음성 상태, 화면 모드, 소리 크기 측정값, 말로 시작한 턴을 최신으로 유지하는 훅입니다.
 * @module features/voice-status/hooks/useVoiceStatus
 */

"use client";

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import {
  openVoiceStatusStream,
  requestScreenMode,
  requestSecondaryView,
  requestVoiceStop,
  type StatusEventHandlers,
} from "@/features/voice-status/services/voiceStatusClient";
import {
  UNAVAILABLE_STATUS,
  type LevelReading,
  type ScreenMode,
  type SecondaryView,
  type VoiceStatus,
  type VoiceTurn,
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
  /** 말로 시작한 턴의 지금 모습. 아직 없었으면 null */
  voiceTurn: VoiceTurn | null;
  /** 화면 모드를 바꿉니다. 바로 이 화면에 반영하고 백엔드에 알립니다. */
  changeScreenMode: (mode: ScreenMode) => void;
  /** 보조 모니터에 띄울 것(UI-11). 아직 듣지 못했으면 null */
  secondaryView: SecondaryView | null;
  /** 보조 모니터에 띄울 것을 바꿉니다. */
  changeSecondaryView: (view: SecondaryView) => void;
  /** 프라이데이의 말하기와 답 만들기를 멈춥니다(정지 단추). */
  stopVoice: () => void;
};

/**
 * 스트림이 끊겼을 때, 하던 턴을 끝난 것으로 바꿉니다. 끝났다는 사건을 놓쳤을 수 있으므로
 * 대화 판이 기록된 메시지를 다시 읽게 합니다.
 * @param {VoiceTurn | null} turn - 마지막으로 받은 턴
 * @returns {VoiceTurn | null} 끝난 것으로 바꾼 턴
 */
function closeTurn(turn: VoiceTurn | null): VoiceTurn | null {
  if (turn === null || turn.phase === "done") {
    return turn;
  }
  return { ...turn, phase: "done" };
}

export type StatusStreamTaps = {
  /** 같은 스트림으로 오는 다른 기능의 사건을 받는 함수들. 사건 이름으로 찾습니다. */
  events: StatusEventHandlers;
  /** 스트림이 끊겼을 때. 할 일이 없으면 비웁니다. */
  onDown?: () => void;
};

/**
 * 상태 스트림을 열어 음성 상태와 화면 모드를 돌려줍니다.
 * @param {StatusStreamTaps} [taps] - 같은 스트림으로 오는 다른 기능의 사건을 받을 곳.
 *   사건 이름은 처음 그릴 때의 것만 쓰고, 함수는 바뀌어도 최신 것을 부릅니다.
 * @returns {VoicePresence} 음성 상태, 화면 모드, 측정값, 말로 시작한 턴, 화면 모드를 바꾸는 함수, 정지 함수
 */
export function useVoiceStatus(taps?: StatusStreamTaps): VoicePresence {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [screenMode, setScreenMode] = useState<ScreenMode>(INITIAL_SCREEN_MODE);
  const [secondaryView, setSecondaryView] = useState<SecondaryView | null>(null);
  const [voiceTurn, setVoiceTurn] = useState<VoiceTurn | null>(null);
  const levels = useRef<LevelReading | null>(null);
  // 스트림을 다시 열지 않고도 최신 함수를 부르도록 ref에 둡니다.
  const tapsRef = useRef<StatusStreamTaps | undefined>(taps);

  useEffect(() => {
    tapsRef.current = taps;
  }, [taps]);

  useEffect(() => {
    // 다른 기능의 사건은 이름마다 최신 함수로 이어 줍니다.
    const extraEvents: Record<string, (data: unknown) => void> = {};
    for (const name of Object.keys(tapsRef.current?.events ?? {})) {
      extraEvents[name] = (data) => tapsRef.current?.events[name]?.(data);
    }

    // 스트림을 열고, 사건마다 화면 상태에 반영합니다.
    return openVoiceStatusStream({
      extraEvents,
      onVoice: setStatus,
      onScreenMode: setScreenMode,
      onSecondaryView: setSecondaryView,
      onLevel: (sample) => {
        levels.current = { sample, receivedAtMs: performance.now() };
      },
      onTurn: setVoiceTurn,
      onDown: () => {
        levels.current = null;
        setStatus(UNAVAILABLE_STATUS);
        setVoiceTurn(closeTurn);
        tapsRef.current?.onDown?.();
      },
    });
  }, []);

  const changeScreenMode = useCallback((mode: ScreenMode): void => {
    // 단추를 누르면 바로 바뀌어 보이게 합니다. 백엔드에 닿지 못해도 이 화면은 바뀌고,
    // 스트림이 다시 이어지면 백엔드의 모드를 따릅니다.
    setScreenMode(mode);
    void requestScreenMode(mode);
  }, []);

  const changeSecondaryView = useCallback((view: SecondaryView): void => {
    // 고르면 바로 바뀌어 보이게 합니다. 저장된 값은 상태 스트림으로 다시 옵니다.
    setSecondaryView(view);
    void requestSecondaryView(view);
  }, []);

  const stopVoice = useCallback((): void => {
    // 멈춘 결과는 상태 스트림으로 옵니다(상태와, 끝난 턴).
    void requestVoiceStop();
  }, []);

  return {
    status,
    screenMode,
    levels,
    voiceTurn,
    changeScreenMode,
    secondaryView,
    changeSecondaryView,
    stopVoice,
  };
}
