/**
 * @file useHotkeys.ts
 * @description 설정 창의 단축키 탭이 쓰는 훅 — 전역 단축키를 읽고, 하나씩 바꿉니다.
 * @module features/settings/hooks/useHotkeys
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestHotkeys, requestSaveHotkey } from "@/features/settings/services/hotkeysClient";
import type { HotkeyChange, HotkeysStatus } from "@/features/settings/types/hotkeys";

/** 상태를 다시 읽는 간격(밀리초). 호스트 에이전트가 다시 붙었는지 알 수 있게 가끔 묻습니다. */
const REFRESH_MS = 10_000;

export type HotkeysView = {
  /** 단축키의 상태. 아직 읽지 못했으면 null */
  status: HotkeysStatus | null;
  /** 바꾸는 요청을 보내는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 단축키 하나를 바꿉니다. */
  save: (change: HotkeyChange) => void;
};

/**
 * 전역 단축키의 상태와 바꾸는 동작을 돌려줍니다. 탭이 열려 있는 동안 다시 읽습니다.
 * @returns {HotkeysView} 상태와 동작
 */
export function useHotkeys(): HotkeysView {
  const [status, setStatus] = useState<HotkeysStatus | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 바꾸는 동안 온 앞선 상태가 바꾼 뒤의 상태를 덮지 않게 합니다.
  const isSavingRef = useRef(false);

  // 탭이 열려 있는 동안 다시 읽습니다. 닫힌 뒤에 온 답은 버립니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestHotkeys();
      if (!isMountedRef.current || isSavingRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setStatus(result.value);
    };
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, []);

  const save = useCallback((change: HotkeyChange): void => {
    const run = async (): Promise<void> => {
      isSavingRef.current = true;
      setIsSaving(true);
      const result = await requestSaveHotkey(change);
      isSavingRef.current = false;
      if (!isMountedRef.current) {
        return;
      }
      setIsSaving(false);
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setStatus(result.value);
    };
    void run();
  }, []);

  return { status, isSaving, noticeCode, save };
}
