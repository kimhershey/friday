/**
 * @file useStartup.ts
 * @description 첫 설정 화면이 쓰는 훅 — 자동 시작, 깨우기 타이머, 자동 로그인의 상태와 시작할 때의 모드를 읽고 바꿉니다.
 * @module features/first-run/hooks/useStartup
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestSaveStartup, requestStartup } from "@/features/first-run/services/startupClient";
import type { StartupPatch, StartupStatus } from "@/features/first-run/types/startup";

/** 상태를 다시 읽는 간격(밀리초). 읽을 때마다 PC가 Windows의 설정을 물어보므로 길게 둡니다. */
const REFRESH_MS = 10_000;

export type StartupView = {
  /** 자동 시작의 상태. 아직 읽지 못했으면 null */
  status: StartupStatus | null;
  /** 바꾸는 요청을 보내는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 적은 설정을 바꿉니다. */
  save: (patch: StartupPatch) => void;
};

/**
 * 자동 시작의 상태와 바꾸는 동작을 돌려줍니다. 첫 설정 화면이 열려 있는 동안 다시 읽습니다.
 * @returns {StartupView} 상태와 동작
 */
export function useStartup(): StartupView {
  const [status, setStatus] = useState<StartupStatus | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 바꾸는 동안 온 앞선 상태가 바꾼 뒤의 상태를 덮지 않게 합니다.
  const isSavingRef = useRef(false);
  // 지금의 안내가 읽기 실패에서 온 것인지. 그렇다면 다음 읽기가 성공할 때 지웁니다(저장 실패의 안내는 남김).
  const isLoadNoticeRef = useRef(false);

  // 화면이 열려 있는 동안 다시 읽습니다. 닫힌 뒤에 온 답은 버립니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestStartup();
      if (!isMountedRef.current || isSavingRef.current) {
        return;
      }
      if (!result.ok) {
        isLoadNoticeRef.current = true;
        setNoticeCode(result.code);
        return;
      }
      if (isLoadNoticeRef.current) {
        isLoadNoticeRef.current = false;
        setNoticeCode(null);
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

  const save = useCallback((patch: StartupPatch): void => {
    const run = async (): Promise<void> => {
      isSavingRef.current = true;
      setIsSaving(true);
      const result = await requestSaveStartup(patch);
      isSavingRef.current = false;
      if (!isMountedRef.current) {
        return;
      }
      setIsSaving(false);
      isLoadNoticeRef.current = false;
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
