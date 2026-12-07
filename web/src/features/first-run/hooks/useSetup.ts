/**
 * @file useSetup.ts
 * @description 첫 설정 화면이 쓰는 훅 — 이 PC의 점검과 모델의 상태를 다시 읽고, 첫 설정을 마칩니다.
 * @module features/first-run/hooks/useSetup
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestCompleteSetup, requestSetup } from "@/features/first-run/services/setupClient";
import type { SetupStatus } from "@/features/first-run/types/setup";

/** 상태를 다시 확인하는 간격(밀리초). 모델을 가져오거나 서버가 뜨는 것이 곧 보이게 짧게 둡니다. */
const REFRESH_MS = 5_000;

export type SetupView = {
  /** 첫 설정의 상태 */
  status: SetupStatus;
  /** 마치는 요청을 보내는 중인지 */
  isCompleting: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 첫 설정을 마칩니다. 마쳤으면 true를 돌려줍니다. */
  complete: () => Promise<boolean>;
};

/**
 * 첫 설정의 상태와 마치는 동작을 돌려줍니다.
 * @param {SetupStatus} initialStatus - 웹 서버가 화면을 처음 그릴 때 읽어 둔 상태
 * @returns {SetupView} 상태와 동작
 */
export function useSetup(initialStatus: SetupStatus): SetupView {
  const [status, setStatus] = useState<SetupStatus>(initialStatus);
  const [isCompleting, setIsCompleting] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  // 화면이 열려 있는 동안 다시 확인합니다. 닫힌 뒤에 온 답은 버립니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestSetup();
      if (!isMountedRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setNoticeCode(null);
      setStatus(result.value);
    };
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, []);

  const complete = useCallback(async (): Promise<boolean> => {
    setIsCompleting(true);
    const result = await requestCompleteSetup();
    if (!isMountedRef.current) {
      return result.ok;
    }
    setIsCompleting(false);
    if (!result.ok) {
      setNoticeCode(result.code);
      return false;
    }
    setNoticeCode(null);
    setStatus(result.value);
    return true;
  }, []);

  return { status, isCompleting, noticeCode, complete };
}
