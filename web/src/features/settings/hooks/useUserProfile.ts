/**
 * @file useUserProfile.ts
 * @description 설정 창의 시스템 탭과 첫 설정 화면이 쓰는 훅 — 프라이데이가 사용자를 부르는 이름을 가져오고, 바꾼 이름을 저장합니다.
 * @module features/settings/hooks/useUserProfile
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestSaveCallName,
  requestUserProfile,
} from "@/features/settings/services/userProfileClient";

export type UserProfileView = {
  /** 지금의 부르는 이름. 아직 받지 못했으면 null, 정하지 않았으면 빈 글 */
  callName: string | null;
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 부르는 이름을 저장합니다. 저장했으면 true */
  save: (callName: string) => Promise<boolean>;
};

/**
 * 부르는 이름과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {UserProfileView} 이름, 상태, 동작
 */
export function useUserProfile(): UserProfileView {
  const [callName, setCallName] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  // 처음 그릴 때 저장된 이름을 가져옵니다. 닫힌 뒤에 온 답은 버립니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const loaded = await requestUserProfile();
      if (!isMountedRef.current) {
        return;
      }
      if (!loaded.ok) {
        setNoticeCode(loaded.code);
        return;
      }
      setCallName(loaded.value.callName);
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const save = useCallback(async (nextName: string): Promise<boolean> => {
    setIsSaving(true);
    const saved = await requestSaveCallName(nextName);
    if (!isMountedRef.current) {
      return saved.ok;
    }
    setIsSaving(false);
    if (!saved.ok) {
      setNoticeCode(saved.code);
      return false;
    }
    setNoticeCode(null);
    setCallName(saved.value.callName);
    return true;
  }, []);

  return { callName, isSaving, noticeCode, save };
}
