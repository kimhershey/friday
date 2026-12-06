/**
 * @file useProcedures.ts
 * @description 작업 창의 "저장된 절차" 탭이 쓰는 훅 — 저장한 절차의 목록을 가져와 창이 열려 있는 동안 최신으로 유지하고, 지우기를 요청합니다.
 * @module features/procedures/hooks/useProcedures
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  requestDeleteProcedure,
  requestProcedures,
} from "@/features/procedures/services/procedureClient";
import type { ProcedureBoard } from "@/features/procedures/types/procedure";

/** 창이 열려 있는 동안 목록을 다시 묻는 간격(ms). 말로 저장하거나 지운 절차가 이 간격 안에 보입니다. */
const PROCEDURES_REFRESH_MS = 5000;

export type ProceduresView = {
  /** 저장한 절차의 목록. 아직 받지 못했으면 null */
  board: ProcedureBoard | null;
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 지우는 중인 절차의 번호. 없으면 null */
  busyId: string | null;
  /** 절차를 지우고 목록을 다시 가져옵니다. */
  remove: (procedureId: string) => void;
};

/**
 * 저장한 절차의 목록과 그것을 지우는 동작을 돌려줍니다.
 * @returns {ProceduresView} 목록, 상태, 동작
 */
export function useProcedures(): ProceduresView {
  const [board, setBoard] = useState<ProcedureBoard | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadNoticeCode, setLoadNoticeCode] = useState<string | null>(null);
  const [actionNoticeCode, setActionNoticeCode] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const isMountedRef = useRef(true);

  /** 목록을 다시 가져와 화면에 입힙니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestProcedures();
    if (!isMountedRef.current) {
      return;
    }
    setIsLoading(false);
    if (!result.ok) {
      setLoadNoticeCode(result.code);
      return;
    }
    setLoadNoticeCode(null);
    setBoard(result.value);
  }, []);

  // 창이 열릴 때 가져오고, 열려 있는 동안 다시 묻습니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    const timer = window.setInterval(() => void load(), PROCEDURES_REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [refresh]);

  const remove = useCallback(
    (procedureId: string): void => {
      const run = async (): Promise<void> => {
        setBusyId(procedureId);
        const result = await requestDeleteProcedure(procedureId);
        if (!isMountedRef.current) {
          return;
        }
        setActionNoticeCode(result.ok ? null : result.code);
        await refresh();
        if (isMountedRef.current) {
          setBusyId(null);
        }
      };
      void run();
    },
    [refresh],
  );

  return {
    board,
    isLoading,
    noticeCode: actionNoticeCode ?? loadNoticeCode,
    busyId,
    remove,
  };
}
