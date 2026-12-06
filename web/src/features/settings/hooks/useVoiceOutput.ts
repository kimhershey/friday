/**
 * @file useVoiceOutput.ts
 * @description 설정 창의 음성 탭이 쓰는 훅 — 프라이데이가 말하는 속도와 음량을 가져오고, 바꾼 항목을 바로 저장합니다.
 * @module features/settings/hooks/useVoiceOutput
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestVoiceOutput,
  requestSaveVoiceOutput,
} from "@/features/settings/services/voiceOutputClient";
import type { VoiceOutput, VoiceOutputPatch } from "@/features/settings/types/voiceOutput";

/** 말로 바꾼 값("천천히 말해 줘")을 화면에 옮기려고 다시 확인하는 간격(밀리초). */
const REFRESH_INTERVAL_MS = 10_000;

export type VoiceOutputView = {
  /** 말하는 속도와 음량. 아직 받지 못했으면 null */
  settings: VoiceOutput | null;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 적은 항목만 바꿔 저장합니다. */
  change: (patch: VoiceOutputPatch) => void;
};

/**
 * 말하는 속도와 음량, 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {VoiceOutputView} 설정, 상태, 동작
 */
export function useVoiceOutput(): VoiceOutputView {
  const [settings, setSettings] = useState<VoiceOutput | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const savingCountRef = useRef(0);

  /** 받은 결과를 화면에 입힙니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const accept = useCallback((result: ApiResult<VoiceOutput>): void => {
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setNoticeCode(null);
    setSettings(result.value);
  }, []);

  // 탭이 열릴 때 가져오고, 열려 있는 동안 말로 바꾼 값이 있는지 다시 확인합니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestVoiceOutput();
      // 저장하는 중에 받은 답은 저장 전의 값일 수 있어 버립니다.
      if (savingCountRef.current === 0) {
        accept(result);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_INTERVAL_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [accept]);

  const change = useCallback((patch: VoiceOutputPatch): void => {
    const save = async (): Promise<void> => {
      // 고른 값을 먼저 화면에 입히고 저장합니다.
      savingCountRef.current += 1;
      setIsSaving(true);
      setSettings((current) => (current === null ? current : { ...current, ...patch }));
      const saved = await requestSaveVoiceOutput(patch);
      savingCountRef.current -= 1;
      if (!isMountedRef.current) {
        return;
      }

      // 뒤따르는 저장이 없을 때만 받은 값을 입힙니다.
      const isLatest = savingCountRef.current === 0;
      if (isLatest) {
        setIsSaving(false);
      }
      if (saved.ok) {
        if (isLatest) {
          setNoticeCode(null);
          setSettings(saved.value);
        }
        return;
      }

      // 저장하지 못했으면 오류를 알리고, 저장되어 있는 값으로 되돌립니다.
      setNoticeCode(saved.code);
      const stored = await requestVoiceOutput();
      if (stored.ok && isMountedRef.current && savingCountRef.current === 0) {
        setSettings(stored.value);
      }
    };
    void save();
  }, []);

  return { settings, isSaving, noticeCode, change };
}
