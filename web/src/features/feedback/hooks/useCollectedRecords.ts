/**
 * @file useCollectedRecords.ts
 * @description 학습 데이터 창의 내보내기 탭이 쓰는 훅 — 민감한 도구의 결과를 뺄지를 가져와 바꾸고, 모은 기록을 지웁니다(TR-13).
 * @module features/feedback/hooks/useCollectedRecords
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestCollectedClear,
  requestSensitiveExclusion,
  requestSensitiveExclusionSave,
} from "@/features/feedback/services/exportClient";
import type { ClearedRecords } from "@/features/feedback/types/export";

export type CollectedRecordsView = {
  /** 민감한 도구의 결과를 빼는 중인지. 첫 답이 오기 전에는 null */
  isExcluding: boolean | null;
  /** 지우는 중인지 */
  isClearing: boolean;
  /** 가장 나중에 지운 수. 지운 적이 없으면 null */
  cleared: ClearedRecords | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 민감한 도구의 결과를 뺄지를 바꿉니다. */
  changeExclusion: (isExcluding: boolean) => Promise<void>;
  /** 모은 기록을 모두 지웁니다. 지웠으면 true */
  clear: () => Promise<boolean>;
};

/**
 * 민감한 도구의 결과를 빼는 설정과 모은 기록을 지우는 동작을 돌려줍니다.
 * @returns {CollectedRecordsView} 설정, 상태, 동작
 */
export function useCollectedRecords(): CollectedRecordsView {
  const [isExcluding, setIsExcluding] = useState<boolean | null>(null);
  const [isClearing, setIsClearing] = useState(false);
  const [cleared, setCleared] = useState<ClearedRecords | null>(null);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  // 탭이 열릴 때 설정을 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const result = await requestSensitiveExclusion();
      if (!isMountedRef.current) {
        return;
      }
      if (!result.ok) {
        setNoticeCode(result.code);
        return;
      }
      setIsExcluding(result.value);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const changeExclusion = useCallback(async (next: boolean): Promise<void> => {
    const result = await requestSensitiveExclusionSave(next);
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setNoticeCode(null);
    setIsExcluding(result.value);
  }, []);

  const clear = useCallback(async (): Promise<boolean> => {
    setIsClearing(true);
    const result = await requestCollectedClear();
    if (!isMountedRef.current) {
      return result.ok;
    }
    setIsClearing(false);
    if (!result.ok) {
      setNoticeCode(result.code);
      return false;
    }
    setNoticeCode(null);
    setCleared(result.value);
    return true;
  }, []);

  return { isExcluding, isClearing, cleared, noticeCode, changeExclusion, clear };
}
