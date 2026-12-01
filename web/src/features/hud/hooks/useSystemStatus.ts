/**
 * @file useSystemStatus.ts
 * @description 구성 요소의 상태를 정해진 간격으로 다시 물어 최신으로 유지하는 훅입니다.
 * @module features/hud/hooks/useSystemStatus
 */

"use client";

import { useEffect, useState } from "react";

import { requestSystemStatus } from "@/features/hud/services/systemStatusClient";
import type { SystemStatus } from "@/features/hud/types/systemStatus";

const DEFAULT_REFRESH_MS = 5000;

export type SystemStatusView = {
  /** 마지막으로 받은 상태. 아직 받지 못했으면 null */
  status: SystemStatus | null;
  /** 첫 답을 기다리는 중인지 */
  isLoading: boolean;
  /** 마지막 요청이 실패했는지 */
  hasFailed: boolean;
};

const INITIAL_VIEW: SystemStatusView = { status: null, isLoading: true, hasFailed: false };

/**
 * 구성 요소의 상태를 가져오고 정해진 간격으로 새로 고칩니다.
 * @param {number} [refreshMs] - 다시 묻는 간격(ms)
 * @returns {SystemStatusView} 상태, 기다리는 중인지, 실패했는지
 */
export function useSystemStatus(refreshMs: number = DEFAULT_REFRESH_MS): SystemStatusView {
  const [view, setView] = useState<SystemStatusView>(INITIAL_VIEW);

  useEffect(() => {
    const abortController = new AbortController();

    // 한 번 묻고 답을 화면 상태에 반영합니다.
    const refresh = async (): Promise<void> => {
      const status = await requestSystemStatus(abortController.signal);
      if (abortController.signal.aborted) {
        return;
      }
      if (status === null) {
        // 실패하면 마지막으로 받은 상태는 남겨 두고 실패만 표시합니다.
        setView((previous) => ({ status: previous.status, isLoading: false, hasFailed: true }));
        return;
      }
      setView({ status, isLoading: false, hasFailed: false });
    };

    // 바로 한 번 묻고, 그 뒤로는 간격마다 묻습니다.
    void refresh();
    const timer = window.setInterval(() => void refresh(), refreshMs);

    return () => {
      abortController.abort();
      window.clearInterval(timer);
    };
  }, [refreshMs]);

  return view;
}
