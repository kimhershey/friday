/**
 * @file useYieldSettings.ts
 * @description 설정 창의 운영 모드 탭이 쓰는 훅 — GPU를 양보하는 규칙을 가져오고, 양보하는 방식과 양보할 프로그램을 바꿉니다.
 * @module features/settings/hooks/useYieldSettings
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import { withProgram, withoutProgram } from "@/features/settings/lib/yieldSettings";
import {
  requestSaveYieldMethod,
  requestSaveYieldPrograms,
  requestYieldCandidates,
  requestYieldSettings,
} from "@/features/settings/services/yieldSettingsClient";
import type { YieldMethod, YieldSettings } from "@/features/settings/types/yieldSettings";

export type YieldSettingsView = {
  /** 양보하는 규칙. 아직 받지 못했으면 null */
  settings: YieldSettings | null;
  /** 지금 켜져 있어 고를 만한 프로그램. 알 수 없으면 빈 목록 */
  candidates: string[];
  /** 저장하는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 양보하는 방식을 바꿉니다. */
  changeMethod: (method: YieldMethod) => void;
  /** 프로그램을 하나 더합니다. 더해졌으면 true */
  addProgram: (program: string) => Promise<boolean>;
  /** 프로그램을 하나 뺍니다. */
  removeProgram: (program: string) => void;
};

/**
 * 양보하는 규칙과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {YieldSettingsView} 규칙, 고를 만한 프로그램, 상태, 동작
 */
export function useYieldSettings(): YieldSettingsView {
  const [settings, setSettings] = useState<YieldSettings | null>(null);
  const [candidates, setCandidates] = useState<string[]>([]);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 받은 결과를 화면에 입힙니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const accept = useCallback((result: ApiResult<YieldSettings>): boolean => {
    if (!isMountedRef.current) {
      return false;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return false;
    }
    setNoticeCode(null);
    setSettings(result.value);
    return true;
  }, []);

  // 탭이 열릴 때 규칙과 고를 만한 프로그램을 한 번 가져옵니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      accept(await requestYieldSettings());
      // 고를 만한 프로그램은 알 수 없어도 됩니다. 그때는 이름을 직접 적습니다.
      const found = await requestYieldCandidates();
      if (isMountedRef.current && found.ok) {
        setCandidates(found.value);
      }
    };
    void load();
    return () => {
      isMountedRef.current = false;
    };
  }, [accept]);

  /** 바꾸는 요청을 보내고 바뀐 규칙을 입힙니다. */
  const save = useCallback(
    async (request: () => Promise<ApiResult<YieldSettings>>): Promise<boolean> => {
      setIsSaving(true);
      const isSaved = accept(await request());
      if (isMountedRef.current) {
        setIsSaving(false);
      }
      return isSaved;
    },
    [accept],
  );

  const changeMethod = useCallback(
    (method: YieldMethod): void => void save(() => requestSaveYieldMethod(method)),
    [save],
  );

  const addProgram = useCallback(
    async (program: string): Promise<boolean> => {
      if (settings === null) {
        return false;
      }
      return save(() => requestSaveYieldPrograms(withProgram(settings, program)));
    },
    [save, settings],
  );

  const removeProgram = useCallback(
    (program: string): void => {
      if (settings === null) {
        return;
      }
      void save(() => requestSaveYieldPrograms(withoutProgram(settings, program)));
    },
    [save, settings],
  );

  return { settings, candidates, isSaving, noticeCode, changeMethod, addProgram, removeProgram };
}
