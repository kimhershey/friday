/**
 * @file useMemories.ts
 * @description 기억 목록과 기억 설정을 가져오고, 넣기·고치기·확인·지우기·설정 바꾸기를 한 뒤 최신으로 맞추는 훅입니다.
 * @module features/memory/hooks/useMemories
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestMemories,
  requestMemoryAdd,
  requestMemoryConfirm,
  requestMemoryDelete,
  requestMemoryEdit,
  requestMemoryLimitSave,
  requestMemorySettingSave,
  requestMemorySettings,
} from "@/features/memory/services/memoryClient";
import type {
  MemoryBoard,
  MemorySettingKey,
  MemorySettings,
} from "@/features/memory/types/memory";

/** 창이 열려 있는 동안 목록을 다시 묻는 간격(ms). 대화에서 새로 뽑힌 기억이 보이게 합니다. */
const REFRESH_MS = 5000;

export type MemoriesView = {
  /** 기억 목록과 건수. 첫 답이 오기 전에는 null */
  board: MemoryBoard | null;
  /** 기억 설정. 첫 답이 오기 전에는 null */
  settings: MemorySettings | null;
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 직접 적은 기억을 넣습니다. 넣었으면 true */
  add: (text: string) => Promise<boolean>;
  /** 기억의 글을 고칩니다. 고쳤으면 true */
  edit: (memoryId: string, text: string) => Promise<boolean>;
  /** 확인을 기다리던 기억을 대답에 쓰기로 합니다. */
  confirm: (memoryId: string) => Promise<void>;
  /** 기억 한 건을 지웁니다. */
  remove: (memoryId: string) => Promise<void>;
  /** 기억 설정 한 항목을 바꿉니다. */
  changeSetting: (key: MemorySettingKey, value: boolean) => Promise<void>;
  /** 기억 최대 건수를 바꿉니다. 바꿨으면 true */
  changeLimit: (maxCount: number) => Promise<boolean>;
};

/**
 * 기억 목록, 기억 설정과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {MemoriesView} 목록, 설정, 상태, 동작
 */
export function useMemories(): MemoriesView {
  const [board, setBoard] = useState<MemoryBoard | null>(null);
  const [settings, setSettings] = useState<MemorySettings | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 받은 목록을 상태에 반영합니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const applyBoard = useCallback((result: ApiResult<MemoryBoard>): void => {
    if (!isMountedRef.current) {
      return;
    }
    setIsLoading(false);
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setBoard(result.value);
  }, []);

  /** 받은 설정을 상태에 반영합니다. */
  const applySettings = useCallback((result: ApiResult<MemorySettings>): void => {
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setSettings(result.value);
  }, []);

  const refresh = useCallback(async (): Promise<void> => {
    applyBoard(await requestMemories());
  }, [applyBoard]);

  // 처음 열릴 때 목록과 설정을 함께 가져오고, 열려 있는 동안 목록을 다시 묻습니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      const [boardResult, settingsResult] = await Promise.all([
        requestMemories(),
        requestMemorySettings(),
      ]);
      applyBoard(boardResult);
      applySettings(settingsResult);
    };
    void load();
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [applyBoard, applySettings, refresh]);

  /** 목록을 바꾸는 요청을 보내고, 결과를 알린 뒤 목록을 다시 가져옵니다. */
  const runChange = useCallback(
    async (request: Promise<ApiResult<null>>): Promise<boolean> => {
      const result = await request;
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      await refresh();
      return result.ok;
    },
    [refresh],
  );

  const add = useCallback(
    (text: string): Promise<boolean> => runChange(requestMemoryAdd(text)),
    [runChange],
  );

  const edit = useCallback(
    (memoryId: string, text: string): Promise<boolean> =>
      runChange(requestMemoryEdit(memoryId, text)),
    [runChange],
  );

  const confirm = useCallback(
    async (memoryId: string): Promise<void> => {
      await runChange(requestMemoryConfirm(memoryId));
    },
    [runChange],
  );

  const remove = useCallback(
    async (memoryId: string): Promise<void> => {
      await runChange(requestMemoryDelete(memoryId));
    },
    [runChange],
  );

  const changeSetting = useCallback(
    async (key: MemorySettingKey, value: boolean): Promise<void> => {
      const result = await requestMemorySettingSave(key, value);
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      applySettings(result);
    },
    [applySettings],
  );

  const changeLimit = useCallback(
    async (maxCount: number): Promise<boolean> => {
      const result = await requestMemoryLimitSave(maxCount);
      if (isMountedRef.current) {
        setNoticeCode(result.ok ? null : result.code);
      }
      applySettings(result);
      // 한도를 낮추면 넘는 기억이 버려지므로 목록과 건수를 다시 가져옵니다.
      await refresh();
      return result.ok;
    },
    [applySettings, refresh],
  );

  return {
    board,
    settings,
    isLoading,
    noticeCode,
    add,
    edit,
    confirm,
    remove,
    changeSetting,
    changeLimit,
  };
}
