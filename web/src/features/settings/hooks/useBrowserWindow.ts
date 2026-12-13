/**
 * @file useBrowserWindow.ts
 * @description 설정 창의 시스템 탭이 쓰는 훅 — 프라이데이의 Chrome 창을 띄워 사용자가 로그인해 두게 합니다(WB-06).
 * @module features/settings/hooks/useBrowserWindow
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { requestShowBrowserWindow } from "@/features/settings/services/browserWindowClient";

export type BrowserWindowView = {
  /** 창을 띄워 달라고 보내는 중인지 */
  isOpening: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 창을 띄워 달라고 합니다. */
  open: () => void;
};

/**
 * 프라이데이의 Chrome 창을 띄우는 동작과 그 상태를 돌려줍니다.
 * @returns {BrowserWindowView} 상태와 동작
 */
export function useBrowserWindow(): BrowserWindowView {
  const [isOpening, setIsOpening] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const open = useCallback((): void => {
    const run = async (): Promise<void> => {
      setIsOpening(true);
      const result = await requestShowBrowserWindow();
      // 탭이 닫힌 뒤에 온 답은 버립니다.
      if (!isMountedRef.current) {
        return;
      }
      setIsOpening(false);
      setNoticeCode(result.ok ? null : result.code);
    };
    void run();
  }, []);

  return { isOpening, noticeCode, open };
}
