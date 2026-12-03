/**
 * @file useSchedules.ts
 * @description 예약 목록을 가져오고, 만들기·고치기·지우기·지금 실행을 한 뒤 최신으로 맞추는 훅입니다.
 * @module features/schedule/hooks/useSchedules
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiResult } from "@/common/types/api";
import {
  requestScheduleCreate,
  requestScheduleDelete,
  requestScheduleRun,
  requestScheduleUpdate,
  requestSchedules,
} from "@/features/schedule/services/scheduleClient";
import type { ScheduleBoard } from "@/features/schedule/types/schedule";

/** 창이 열려 있는 동안 목록을 다시 묻는 간격(ms). 말로 맞춘 예약과 수행한 결과가 보이게 합니다. */
const REFRESH_MS = 5000;

export type SchedulesView = {
  /** 예약 목록. 첫 답이 오기 전에는 null */
  board: ScheduleBoard | null;
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 바꾸는 요청을 보내고 있는지 */
  isBusy: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 예약을 만듭니다. 만들었으면 true */
  create: (body: Record<string, unknown>) => Promise<boolean>;
  /** 예약을 고칩니다. 고쳤으면 true */
  update: (scheduleId: string, body: Record<string, unknown>) => Promise<boolean>;
  /** 예약을 지웁니다. 지웠으면 true */
  remove: (scheduleId: string) => Promise<boolean>;
  /** 명령 예약을 지금 한 번 수행하게 합니다. 받아들였으면 true */
  runNow: (scheduleId: string) => Promise<boolean>;
};

/**
 * 예약 목록과 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {SchedulesView} 목록, 상태, 동작
 */
export function useSchedules(): SchedulesView {
  const [board, setBoard] = useState<ScheduleBoard | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [noticeCode, setNoticeCode] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 목록을 다시 가져와 상태에 반영합니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestSchedules();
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

  // 처음 열릴 때 목록을 가져오고, 열려 있는 동안 다시 묻습니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [refresh]);

  /** 목록을 바꾸는 요청을 보내고, 결과를 알린 뒤 목록을 다시 가져옵니다. */
  const runChange = useCallback(
    async (request: () => Promise<ApiResult<null>>): Promise<boolean> => {
      setIsBusy(true);
      const result = await request();
      if (isMountedRef.current) {
        setIsBusy(false);
        setNoticeCode(result.ok ? null : result.code);
      }
      await refresh();
      return result.ok;
    },
    [refresh],
  );

  const create = useCallback(
    (body: Record<string, unknown>): Promise<boolean> =>
      runChange(() => requestScheduleCreate(body)),
    [runChange],
  );
  const update = useCallback(
    (scheduleId: string, body: Record<string, unknown>): Promise<boolean> =>
      runChange(() => requestScheduleUpdate(scheduleId, body)),
    [runChange],
  );
  const remove = useCallback(
    (scheduleId: string): Promise<boolean> => runChange(() => requestScheduleDelete(scheduleId)),
    [runChange],
  );
  const runNow = useCallback(
    (scheduleId: string): Promise<boolean> => runChange(() => requestScheduleRun(scheduleId)),
    [runChange],
  );

  return { board, isLoading, isBusy, noticeCode, create, update, remove, runNow };
}
