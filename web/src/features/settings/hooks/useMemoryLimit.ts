/**
 * @file useMemoryLimit.ts
 * @description 설정 창의 시스템 탭이 쓰는 훅 — 기억 최대 개수와 지금 저장된 건수를 가져오고, 바꾼 최대 개수를 저장합니다.
 * @module features/settings/hooks/useMemoryLimit
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestMemories,
  requestMemoryLimitSave,
  requestMemorySettings,
} from "@/features/memory/services/memoryClient";

export type MemoryLimitView = {
  /** 지금의 최대 개수. 아직 받지 못했으면 null */
  maxCount: number | null;
  /** 지금 저장된 건수. 아직 받지 못했으면 null */
  total: number | null;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 최대 개수를 저장합니다. 저장했으면 true */
  save: (maxCount: number) => Promise<boolean>;
};

/**
 * 기억 최대 개수, 저장된 건수와 최대 개수를 바꾸는 동작을 돌려줍니다.
 * @returns {MemoryLimitView} 최대 개수, 건수, 상태, 동작
 */
export function useMemoryLimit(): MemoryLimitView {
  const [maxCount, setMaxCount] = useState<number | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 저장된 건수를 다시 가져옵니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const refreshTotal = useCallback(async (): Promise<void> => {
    const board = await requestMemories();
    if (isMountedRef.current && board.ok) {
      setTotal(board.value.total);
    }
  }, []);

  // 탭이 열릴 때 최대 개수와 저장된 건수를 함께 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const [settings] = await Promise.all([requestMemorySettings(), refreshTotal()]);
      if (!isMountedRef.current) {
        return;
      }
      if (!settings.ok) {
        setNoticeCode(settings.code);
        return;
      }
      setMaxCount(settings.value.maxCount);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [refreshTotal]);

  const save = useCallback(
    async (nextCount: number): Promise<boolean> => {
      setIsSaving(true);
      const saved = await requestMemoryLimitSave(nextCount);
      // 한도를 낮추면 넘는 기억이 버려지므로 저장된 건수를 다시 가져옵니다.
      await refreshTotal();
      if (!isMountedRef.current) {
        return saved.ok;
      }
      setIsSaving(false);
      if (!saved.ok) {
        setNoticeCode(saved.code);
        return false;
      }
      setNoticeCode(null);
      setMaxCount(saved.value.maxCount);
      return true;
    },
    [refreshTotal],
  );

  return { maxCount, total, isSaving, noticeCode, save };
}
