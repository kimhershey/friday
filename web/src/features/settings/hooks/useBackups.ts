/**
 * @file useBackups.ts
 * @description 설정 창의 백업 탭이 쓰는 훅 — 백업의 상태를 가져오고, 주기를 바꾸고, 지금 백업을 요청합니다.
 * @module features/settings/hooks/useBackups
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestBackupNow,
  requestBackups,
  requestSaveBackupSchedule,
} from "@/features/settings/services/backupClient";
import type { BackupOverview, BackupSchedule } from "@/features/settings/types/backup";

/** 백업을 만드는 동안 상태를 다시 확인하는 간격(밀리초). */
const RUNNING_REFRESH_MS = 3_000;
/** 그 밖의 때에 상태를 다시 확인하는 간격(밀리초). */
const IDLE_REFRESH_MS = 30_000;

export type BackupsView = {
  /** 백업의 상태. 아직 받지 못했으면 null */
  overview: BackupOverview | null;
  /** 요청을 보내는 중인지 */
  isSaving: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 자동 백업의 주기를 바꿉니다. */
  changeSchedule: (schedule: BackupSchedule) => void;
  /** 지금 백업을 만들어 달라고 합니다. */
  backupNow: () => void;
};

/**
 * 백업의 상태와 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {BackupsView} 상태와 동작
 */
export function useBackups(): BackupsView {
  const [overview, setOverview] = useState<BackupOverview | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);
  const isRunning = overview?.isRunning ?? false;

  /** 받은 결과를 화면에 입힙니다. 탭이 닫힌 뒤에 온 답은 버립니다. */
  const accept = useCallback((result: ApiResult<BackupOverview>): void => {
    if (!isMountedRef.current) {
      return;
    }
    if (!result.ok) {
      setNoticeCode(result.code);
      return;
    }
    setNoticeCode(null);
    setOverview(result.value);
  }, []);

  // 탭이 열릴 때 가져오고, 열려 있는 동안 다시 확인합니다. 만드는 중에는 더 자주 봅니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      accept(await requestBackups());
    };
    void load();
    const interval = isRunning ? RUNNING_REFRESH_MS : IDLE_REFRESH_MS;
    const timer = window.setInterval(() => void load(), interval);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [accept, isRunning]);

  /** 요청 하나를 보내고 받은 상태를 입힙니다. */
  const send = useCallback(
    (request: () => Promise<ApiResult<BackupOverview>>): void => {
      const run = async (): Promise<void> => {
        setIsSaving(true);
        const result = await request();
        if (isMountedRef.current) {
          setIsSaving(false);
        }
        accept(result);
      };
      void run();
    },
    [accept],
  );

  const changeSchedule = useCallback(
    (schedule: BackupSchedule): void => send(() => requestSaveBackupSchedule(schedule)),
    [send],
  );
  const backupNow = useCallback((): void => send(requestBackupNow), [send]);

  return { overview, isSaving, noticeCode, changeSchedule, backupNow };
}
