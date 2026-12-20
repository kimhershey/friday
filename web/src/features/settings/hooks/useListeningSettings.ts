/**
 * @file useListeningSettings.ts
 * @description 설정 창의 음성 탭이 쓰는 훅 — 호출어 감도와 이어서 듣는 시간을 가져오고, 바꾼 항목을 바로 저장합니다.
 * @module features/settings/hooks/useListeningSettings
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestListeningSettings,
  requestSaveListeningSettings,
} from "@/features/settings/services/listeningClient";
import type { ListeningPatch, ListeningSettings } from "@/features/settings/types/listening";

/** 호스트 에이전트가 붙거나 떨어진 것을 화면에 옮기려고 다시 확인하는 간격(밀리초). */
const REFRESH_INTERVAL_MS = 10_000;

export type ListeningSettingsView = {
  /** 듣기 설정. 아직 받지 못했으면 null */
  settings: ListeningSettings | null;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 적은 항목만 바꿔 저장합니다. */
  change: (patch: ListeningPatch) => void;
};

/**
 * 듣기 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @param {number} refreshIntervalMs - 다시 확인하는 간격(밀리초). 첫 설정 화면은 호출어 준비가 끝난 것을 곧 보이려고 짧게 줍니다.
 * @returns {ListeningSettingsView} 설정, 상태, 동작
 */
export function useListeningSettings(
  refreshIntervalMs: number = REFRESH_INTERVAL_MS,
): ListeningSettingsView {
  const [settings, setSettings] = useState<ListeningSettings | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const savingCountRef = useRef(0);

  /** 받은 결과를 화면에 입힙니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const accept = useCallback((result: ApiResult<ListeningSettings>): void => {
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

  // 탭이 열릴 때 가져오고, 열려 있는 동안 호스트 에이전트의 상태를 다시 확인합니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestListeningSettings();
      // 저장하는 중에 받은 답은 저장 전의 값일 수 있어 버립니다.
      if (savingCountRef.current === 0) {
        accept(result);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), refreshIntervalMs);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [accept, refreshIntervalMs]);

  const change = useCallback((patch: ListeningPatch): void => {
    const save = async (): Promise<void> => {
      // 고른 값을 먼저 화면에 입히고 저장합니다.
      savingCountRef.current += 1;
      setIsSaving(true);
      setSettings((current) => (current === null ? current : { ...current, ...patch }));
      const saved = await requestSaveListeningSettings(patch);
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

      // 바꾸지 못했으면 오류를 알리고, 호스트 에이전트가 쓰고 있는 값으로 되돌립니다.
      setNoticeCode(saved.code);
      const stored = await requestListeningSettings();
      if (stored.ok && isMountedRef.current && savingCountRef.current === 0) {
        setSettings(stored.value);
      }
    };
    void save();
  }, []);

  return { settings, isSaving, noticeCode, change };
}
