/**
 * @file useVisualContent.ts
 * @description 설정 창의 화면 탭이 쓰는 훅 — "눈으로 봐야 할 내용이 생기면" 할 일을 가져오고, 고르면 바로 저장합니다(UI-12).
 * @module features/settings/hooks/useVisualContent
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestSaveVisualContent,
  requestVisualContent,
} from "@/features/settings/services/visualContentClient";
import type {
  VisualContentAction,
  VisualContentControl,
} from "@/features/settings/types/visualContent";

/**
 * 눈으로 봐야 할 내용이 생겼을 때 할 일과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {VisualContentControl} 고른 할 일, 오류의 코드, 바꾸는 동작
 */
export function useVisualContent(): VisualContentControl {
  const [action, setAction] = useState<VisualContentAction | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  // 마지막으로 저장된 값. 저장하지 못하면 이 값으로 되돌립니다.
  const savedRef = useRef<VisualContentAction | null>(null);

  // 탭이 열릴 때 한 번 가져옵니다. 이 값은 설정 창에서만 바꿉니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestVisualContent();
      if (!isMountedRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      savedRef.current = result.value;
      setAction(result.value);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const change = useCallback((next: VisualContentAction): void => {
    const save = async (): Promise<void> => {
      // 고른 값을 먼저 화면에 입히고 저장합니다.
      setAction(next);
      const saved = await requestSaveVisualContent(next);
      if (!isMountedRef.current) {
        return;
      }
      if (saved.ok) {
        savedRef.current = saved.value;
        setNoticeCode(null);
        setAction(saved.value);
        return;
      }
      // 저장하지 못했으면 알리고 저장된 값으로 되돌립니다.
      setNoticeCode(saved.code);
      setAction(savedRef.current);
    };
    void save();
  }, []);

  return { action, noticeCode, change };
}
