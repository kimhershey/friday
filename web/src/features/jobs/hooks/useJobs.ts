/**
 * @file useJobs.ts
 * @description 작업 창이 쓰는 훅 — 작업의 목록을 가져와 창이 열려 있는 동안 최신으로 유지하고, 고른 작업의 진행 기록을 가져오고, 취소를 요청합니다.
 * @module features/jobs/hooks/useJobs
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { isFinished } from "@/features/jobs/lib/jobView";
import { requestCancelJob, requestJob, requestJobs } from "@/features/jobs/services/jobClient";
import type { JobBoard, JobDetail } from "@/features/jobs/types/job";

/** 창이 열려 있는 동안 작업의 진행을 다시 묻는 간격(ms). */
const JOBS_REFRESH_MS = 3000;

export type JobsView = {
  /** 작업의 목록. 아직 받지 못했으면 null */
  board: JobBoard | null;
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 진행 기록을 펼친 작업의 번호. 없으면 null */
  selectedId: string | null;
  /** 펼친 작업의 진행 기록. 아직 받지 못했으면 null */
  detail: JobDetail | null;
  /** 진행 기록을 펼칠 작업을 고릅니다. null이면 접습니다. */
  select: (jobId: string | null) => void;
  /** 작업의 취소를 요청하고 목록을 다시 가져옵니다. */
  cancel: (jobId: string) => void;
};

/**
 * 작업의 목록, 고른 작업의 진행 기록, 그것을 바꾸는 동작을 돌려줍니다.
 * @returns {JobsView} 목록, 상태, 동작
 */
export function useJobs(): JobsView {
  const [board, setBoard] = useState<JobBoard | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadNoticeCode, setLoadNoticeCode] = useState<string | null>(null);
  const [actionNoticeCode, setActionNoticeCode] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const isMountedRef = useRef(true);

  /** 목록을 다시 가져와 화면에 입힙니다. 창이 닫힌 뒤에 온 답은 버립니다. */
  const refresh = useCallback(async (): Promise<void> => {
    const result = await requestJobs();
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

  // 창이 열릴 때 가져오고, 열려 있는 동안 진행을 다시 묻습니다.
  useEffect(() => {
    isMountedRef.current = true;
    const load = async (): Promise<void> => {
      await refresh();
    };
    void load();
    const timer = window.setInterval(() => void load(), JOBS_REFRESH_MS);
    return () => {
      isMountedRef.current = false;
      window.clearInterval(timer);
    };
  }, [refresh]);

  // 고른 작업의 진행 기록을 가져옵니다. 끝난 작업의 기록은 더 바뀌지 않으므로 한 번만 가져옵니다.
  useEffect(() => {
    if (selectedId === null) {
      return;
    }
    let isCurrent = true;
    let timer: number | null = null;
    const stop = (): void => {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
    };
    const load = async (): Promise<void> => {
      const result = await requestJob(selectedId);
      if (!isCurrent) {
        return;
      }
      if (!result.ok) {
        setActionNoticeCode(result.code);
        stop();
        return;
      }
      setDetail(result.value);
      if (isFinished(result.value.job)) {
        stop();
      }
    };
    void load();
    timer = window.setInterval(() => void load(), JOBS_REFRESH_MS);
    return () => {
      isCurrent = false;
      stop();
    };
  }, [selectedId]);

  const select = useCallback((jobId: string | null): void => {
    setActionNoticeCode(null);
    setSelectedId(jobId);
  }, []);

  const cancel = useCallback(
    (jobId: string): void => {
      const run = async (): Promise<void> => {
        const result = await requestCancelJob(jobId);
        if (!isMountedRef.current) {
          return;
        }
        setActionNoticeCode(result.ok ? null : result.code);
        await refresh();
      };
      void run();
    },
    [refresh],
  );

  // 다른 작업의 기록이 잠깐 보이지 않게, 고른 작업의 기록일 때만 내줍니다.
  const isDetailOfSelected = detail !== null && detail.job.id === selectedId;
  return {
    board,
    isLoading,
    noticeCode: actionNoticeCode ?? loadNoticeCode,
    selectedId,
    detail: isDetailOfSelected ? detail : null,
    select,
    cancel,
  };
}
