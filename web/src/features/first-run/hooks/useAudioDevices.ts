/**
 * @file useAudioDevices.ts
 * @description 첫 설정의 마이크와 스피커 단계가 쓰는 훅 — 소리 장치의 상태를 자주 다시 읽고, 장치를 바꾸고, 시험 소리를 냅니다.
 * @module features/first-run/hooks/useAudioDevices
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { isHeard } from "@/features/first-run/lib/audioView";
import {
  requestAudioDevices,
  requestSelectAudioDevices,
  requestTestTone,
} from "@/features/first-run/services/audioClient";
import type { AudioDeviceKind, AudioDevices } from "@/features/first-run/types/audio";

/** 상태를 다시 읽는 간격(밀리초). 말해 보는 소리가 곧 보이게 짧게 둡니다. */
const REFRESH_MS = 1_000;

export type AudioDevicesView = {
  /** 소리 장치의 상태. 아직 읽지 못했으면 null */
  devices: AudioDevices | null;
  /** 지금 고른 마이크로 충분히 큰 소리가 한 번이라도 들어왔는지 */
  hasHeard: boolean;
  /** 장치를 바꾸는 요청을 보내는 중인지 */
  isSelecting: boolean;
  /** 시험 소리를 내는 중인지 */
  isPlaying: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 쓸 장치를 바꿉니다. 빈 글이면 운영체제의 기본 장치입니다. */
  select: (kind: AudioDeviceKind, name: string) => void;
  /** 고른 스피커로 시험 소리를 냅니다. */
  playTestTone: () => void;
};

/**
 * 소리 장치의 상태와 바꾸는 동작을 돌려줍니다. 단계가 보이는 동안만 다시 읽습니다.
 * @returns {AudioDevicesView} 상태와 동작
 */
export function useAudioDevices(): AudioDevicesView {
  const [devices, setDevices] = useState<AudioDevices | null>(null);
  const [hasHeard, setHasHeard] = useState(false);
  const [isSelecting, setIsSelecting] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 장치를 바꾸는 동안 온 앞선 상태가 바꾼 뒤의 상태를 덮지 않게 합니다.
  const isSelectingRef = useRef(false);

  /** 읽은 상태를 화면에 반영합니다. */
  const apply = useCallback((next: AudioDevices): void => {
    setDevices(next);
    if (isHeard(next)) {
      setHasHeard(true);
    }
  }, []);

  // 단계가 보이는 동안 다시 읽습니다. 닫힌 뒤에 온 답은 버립니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestAudioDevices();
      if (!isMountedRef.current || isSelectingRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      apply(result.value);
    };
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [apply]);

  const select = useCallback(
    (kind: AudioDeviceKind, name: string): void => {
      const run = async (): Promise<void> => {
        isSelectingRef.current = true;
        setIsSelecting(true);
        const result = await requestSelectAudioDevices({ [kind]: name });
        isSelectingRef.current = false;
        if (!isMountedRef.current) {
          return;
        }
        setIsSelecting(false);
        if (!result.ok) {
          setNoticeCode(result.code);
          return;
        }
        setNoticeCode(null);
        // 마이크를 바꿨으면 새 마이크로 들리는지 처음부터 다시 봅니다.
        if (kind === "input") {
          setHasHeard(false);
        }
        apply(result.value);
      };
      void run();
    },
    [apply],
  );

  const playTestTone = useCallback((): void => {
    const run = async (): Promise<void> => {
      setIsPlaying(true);
      const result = await requestTestTone();
      if (!isMountedRef.current) {
        return;
      }
      setIsPlaying(false);
      setNoticeCode(result.ok ? null : result.code);
    };
    void run();
  }, []);

  return { devices, hasHeard, isSelecting, isPlaying, noticeCode, select, playTestTone };
}
